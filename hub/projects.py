"""Projects (stage 2): the registry, a project's tree and files, and its git state.

Everything stays inside the project's folder: paths are resolved (symlinks and '..' included) and must land under
the project's root, so nothing outside it can be read through the hub (D17). Git is the system `git`, read-only:
status, log and diff never take the index lock (GIT_OPTIONAL_LOCKS=0), so they do not get in the user's way.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import sqlite3
import subprocess
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from types import EllipsisType
from typing import Any

import psutil

from common import hardlinks, samepath
from common.i18n import tr

from .db import utc_now
from .secret_filter import is_secret_file

# folders that are never worth watching, in any project
CACHES = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".tox",
    ".next", ".idea", ".vs",
}  # fmt: skip
# folders that are never shown in a tree that is not a git repository (in a repository, .gitignore decides)
NOISE = CACHES | {"dist", "build", "target"}
MAX_READ_BYTES = 2 * 1024 * 1024
# the hub's data folder, resolved, set as the hub starts: never served through a project
HUB_DATA: Path | None = None
BINARY_SNIFF = 8192
GIT_TIMEOUT_S = 15
MAX_DIFF_BYTES = 400_000
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class ProjectError(Exception):
    """Something about a project or a path in it is wrong; the message is fit to show."""


class GitSilent(ProjectError, subprocess.TimeoutExpired):
    """git did not answer in its time - a hook that hangs, a huge folder with no .gitignore (the «Проекты» audit,
    finding 1). A ProjectError, so whoever shows a project's errors in words (a model's tool, the window's requests,
    the chat's context) shows this one too - and still the TimeoutExpired the older callers of `git` catch."""

    def __init__(self, what: str, timeout: float):
        subprocess.TimeoutExpired.__init__(self, f"git {what}".strip(), timeout)

    def __str__(self) -> str:
        return f"git did not answer in {self.timeout:g} s ({self.cmd})"


@dataclass(frozen=True)
class Project:
    id: str
    name: str
    path: str
    description: str
    cloud_ok: bool
    created_at: str
    updated_at: str

    @property
    def root(self) -> Path:
        return Path(self.path)

    def to_json(self) -> dict[str, Any]:
        return {**asdict(self), "exists": self.root.is_dir()}


def _row(row: sqlite3.Row) -> Project:
    return Project(
        id=row["id"],
        name=row["name"],
        path=row["path"],
        description=row["description"],
        cloud_ok=bool(row["cloud_ok"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


# --- the registry ---


def normalize_root(path: str) -> Path:
    try:
        root = Path(path).expanduser().resolve(strict=True)
    except OSError as exc:
        raise ProjectError(f"no such folder: {path}") from exc
    if not root.is_dir():
        raise ProjectError(f"not a folder: {path}")
    if root.parent == root:
        raise ProjectError("a whole drive cannot be a project; choose its folder")
    return root


def add_project(conn: sqlite3.Connection, path: str, name: str = "", *, own: bool = False) -> Project:
    """A folder becomes a project. Never the hub's data folder or a folder in it (the «Проекты» audit, finding 7): a
    project rooted there has nothing closed in it (`private`) - a model would read the log and list the tokens.
    `own`: the hub's own copy that lives there (the proving ground's), a project of its own by design."""
    root = normalize_root(path)
    if not own and HUB_DATA is not None and root.is_relative_to(HUB_DATA):
        raise ProjectError(tr("папка данных AFO и папки внутри неё не добавляются проектом: в них база, ключи и "
                              "журналы самой AFO"))  # fmt: skip
    if conn.execute("SELECT 1 FROM projects WHERE path = ? COLLATE NOCASE", (str(root),)).fetchone():
        raise ProjectError(f"already a project: {root}")
    project_id = uuid.uuid4().hex[:12]
    conn.execute(
        "INSERT INTO projects (id, name, path) VALUES (?, ?, ?)", (project_id, name.strip() or root.name, str(root))
    )
    return get_project(conn, project_id)


def list_projects(conn: sqlite3.Connection) -> list[Project]:
    """The user's projects - not the proving ground's copies (D45: they live in their runs, by id)."""
    return [_row(r) for r in conn.execute(
        "SELECT * FROM projects WHERE scratch = 0 ORDER BY name COLLATE NOCASE").fetchall()]  # fmt: skip


def get_project(conn: sqlite3.Connection, project_id: str) -> Project:
    row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row is None:
        raise ProjectError(f"no such project: {project_id}")
    return _row(row)


def update_project(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    cloud_ok: bool | None = None,
) -> Project:
    project = get_project(conn, project_id)
    conn.execute(
        "UPDATE projects SET name = ?, description = ?, cloud_ok = ?, updated_at = ? WHERE id = ?",
        (
            (name.strip() or project.name) if name is not None else project.name,
            description if description is not None else project.description,
            int(cloud_ok) if cloud_ok is not None else int(project.cloud_ok),
            utc_now(),
            project_id,
        ),
    )
    return get_project(conn, project_id)


def set_path(conn: sqlite3.Connection, project_id: str, path: Path) -> Project:
    """The project's folder moved (renamed on the same disk, hub/watch.py found it): its new place."""
    conn.execute("UPDATE projects SET path = ?, updated_at = ? WHERE id = ?",
                 (str(path.resolve()), utc_now(), project_id))  # fmt: skip
    return get_project(conn, project_id)


def remove_project(conn: sqlite3.Connection, project_id: str) -> bool:
    return bool(conn.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount)


# --- inside a project ---


def joined(root: Path, rel: str) -> Path:
    """`rel` as the hub's own tools read it, not resolved: from the project's root, `\\` a folder's separator and a
    leading one the project's root, as on Windows; a full path is full - Windows' by its drive, a Mac's from `/` (it
    was taken from the project's root there: a folder of the path's names was made inside the project, the macOS
    plan, M1.4б)."""
    if os.name != "nt" and rel.startswith("/"):
        return Path(rel)
    return root / rel.replace("\\", "/").lstrip("/")


def resolve_inside(root: Path, rel: str) -> Path:
    """`rel` (a path relative to the project, or a full one into it) as an absolute path, refused if it would leave
    the project or reach into the hub's own data - as the disk compares names (common/samepath.py: `DATA/hub.db` on
    a Mac too)."""
    target = joined(root, rel).resolve()
    if not samepath.inside(target, root):
        raise ProjectError("the path leaves the project")
    if private(root, target):
        raise ProjectError("the hub's own data (its database, tokens, logs) is not read or written through a project")
    return target


def keep_private(folder: Path) -> None:
    """The hub's data folder: from now on no path through a project reaches into it."""
    global HUB_DATA
    HUB_DATA = folder.resolve()


def secret_file(root: Path, rel: str) -> bool:
    """A secret file (D10) by the name asked for, or by the file it really is: a link named notes.txt that leads to
    .env is .env, and so is a hard link of it (`linked_secret`) - and a file in the folder it really is in (ВО75): a
    folder link `k` to the project's `.kube` made `k/config` an ordinary name. A path that leads nowhere is not one
    here - reading it says why."""
    if is_secret_file(rel):
        return True
    try:
        target = resolve_inside(root, rel)
        inside = target.relative_to(root.resolve()).as_posix()
        return is_secret_file(target.name) or is_secret_file(inside) or linked_secret(target)
    except ProjectError, OSError, ValueError:
        return False


_DIFF_NAME = re.compile(r"^(?:rename|copy) (?:from|to) (.+)$|^(?:---|\+\+\+) [ab]/(.+?)\t?$", re.M)


def _diff_names(section: str) -> set[str]:
    """Every name a file has in its section of a git diff: the one before and the one after a rename (`diff --git
    a/X b/Y`, `rename from` / `rename to`, `--- a/X` / `+++ b/Y`)."""
    head = section.split("\n@@", 1)[0]
    names = {a or b for a, b in _DIFF_NAME.findall(head)}
    first = head.split("\n", 1)[0].removeprefix("diff --git ")
    if match := re.match(r"a/(.+?) b/", first):  # a name may hold spaces: up to " b/"
        names.add(match.group(1))
    if first.startswith("a/") and " b/" in first:
        half = (len(first) - 5) // 2  # not renamed: "a/<name> b/<name>", whatever the name holds
        if first == f"a/{first[2 : 2 + half]} b/{first[2 : 2 + half]}":
            names.add(first[2 : 2 + half])
        names.add(first.rsplit(" b/", 1)[1])
    return names


def diff_without_secrets(root: Path, diff: str) -> str:
    """A git diff as a model may read it: the section of a secret file is left out whole (D10) - secret by any name
    it has there, so a file renamed into `.env` and changed does not come with its lines (the «Проекты» audit,
    finding 8: only the first name was asked). The rest is the caller's to filter (`clean`)."""
    sections = re.split(r"(?=^diff --git )", diff, flags=re.M)
    return "".join(s for s in sections if not any(secret_file(root, name) for name in _diff_names(s)))


def linked_secret(path: Path, nlink: int | None = None) -> bool:
    """Another name of this file - a hard link (D46, step 13.12) - is a secret file or lies in the hub's data folder:
    then its content is theirs. A file with several names that cannot be listed is taken as one. `nlink` - its link
    count, when the caller has stat'ed it already."""
    others = hardlinks.other_names(path, nlink)
    if others is None:
        return True
    data = HUB_DATA
    return any(is_secret_file(str(o)) or (data is not None and samepath.inside(o, data)) for o in others)


def private(root: Path, target: Path) -> bool:
    """`target` lies in the hub's data folder while the project does not (a checkout of LocalChat keeps it inside:
    tokens, the database, logs, snapshots - D46). A sandbox's or the proving ground's copy lives in that folder and
    is a project of its own: inside it, everything is its. As the disk compares names."""
    if HUB_DATA is None:
        return False
    return samepath.inside(target, HUB_DATA) and not samepath.inside(root.resolve(), HUB_DATA)


def private_part(root: Path) -> str:
    """The hub's data folder as a path inside this project ("data/"), when the project holds it; else ""."""
    if HUB_DATA is None:
        return ""
    names = samepath.below(HUB_DATA, root.resolve())
    return "/".join(names) + "/" if names else ""


def _rel(root: Path, path: Path) -> str:
    return path.relative_to(root).as_posix() if path != root else ""


def git(
    root: Path,
    *args: str,
    timeout: float | None = None,
    input: bytes | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """The one way the hub runs git (D46): reads never take the index lock, git never asks for a password, its
    messages are in English, and a path with Cyrillic in it comes back as it is, not as "\\320\\276...". A git that
    does not answer in `timeout` (GIT_TIMEOUT_S when none is given) is GitSilent."""
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C.UTF-8", **(env or {})}
    limit = GIT_TIMEOUT_S if timeout is None else timeout
    command = ["git", "-C", str(root), "-c", "core.quotepath=false", *args]
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if input is not None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        creationflags=_NO_WINDOW,
    )
    try:
        out, err = process.communicate(input, timeout=limit)
    except subprocess.TimeoutExpired as exc:
        # (the small leftovers, Х2) not subprocess.run: it kills git and then waits for its pipes with no limit, and a
        # hook git started (core.fsmonitor, a hook that hangs) holds them - git and what it started end here, and
        # what still holds a pipe is not waited for past a second (its reading threads end with the pipe)
        _end_tree(process.pid)
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=1.0)
        raise GitSilent(args[0] if args else "", limit) from exc
    except BaseException:
        _end_tree(process.pid)
        raise
    return subprocess.CompletedProcess(command, process.returncode, out, err)


def _end_tree(pid: int) -> None:
    """git and the programs it started, children first (git's own daemons are left alone while git answers: this is
    only for a git past its time)."""
    try:
        top = psutil.Process(pid)
        tree = [top, *top.children(recursive=True)]
    except psutil.Error:
        return
    for process in reversed(tree):
        with contextlib.suppress(psutil.Error):
            process.kill()
    psutil.wait_procs(tree, timeout=2.0)


def is_repo(root: Path) -> bool:
    try:
        result = git(root, "rev-parse", "--is-inside-work-tree")
    except OSError, subprocess.TimeoutExpired:
        return False
    return result.returncode == 0 and result.stdout.strip() == b"true"


def git_ignored(root: Path, paths: set[str]) -> set[str]:
    """Which of `paths` (relative, posix) git ignores; nothing outside a repository (git says so with its exit
    code - no separate question first: the watcher asks on every batch, D46). A tracked file is never ignored,
    whatever .gitignore says."""
    if not paths:
        return set()
    result = git(root, "check-ignore", "--stdin", "-z", input="\0".join(sorted(paths)).encode("utf-8"))
    if result.returncode not in (0, 1):  # 1: none of them is ignored
        return set()
    return {p for p in result.stdout.decode("utf-8", "replace").split("\0") if p}


def _git_visible(root: Path) -> set[str] | None:
    """Files git does not ignore (tracked or not), as posix paths; None outside a repository."""
    if not is_repo(root):
        return None
    result = git(root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
    if result.returncode != 0:
        return None
    return {p for p in result.stdout.decode("utf-8", "replace").split("\0") if p}


def _git_tracked(root: Path) -> set[str]:
    """The files git keeps (posix paths)."""
    result = git(root, "ls-files", "--cached", "-z")
    return {p for p in result.stdout.decode("utf-8", "replace").split("\0") if p} if result.returncode == 0 else set()


def _in_cache(path: str) -> bool:
    return any(part in CACHES for part in path.split("/")[:-1])


def shown_files(root: Path) -> set[str] | None:
    """The files of a project its tree shows, as git has them: not what .gitignore hides, nor a cache folder git
    keeps nothing of (31.4: a project with no .gitignore showed `__pycache__`). None outside git. Asked once for a
    listing of several folders (`tree`'s `shown`): each folder asked git anew - whether it is a repository, then all
    its files (the «Проекты» audit, finding 10)."""
    visible = _git_visible(root)
    if visible is not None and any(_in_cache(p) for p in visible):
        tracked = _git_tracked(root)
        visible = {p for p in visible if p in tracked or not _in_cache(p)}
    return visible


def tree(root: Path, rel: str = "", *, shown: set[str] | EllipsisType | None = ...) -> list[dict[str, Any]]:
    """One folder's entries, folders first: name, path (relative, posix), dir, size. What .gitignore hides is left
    out, and so is a cache folder git keeps nothing of; outside git, well-known noise (node_modules, .venv, caches)
    is. `shown`: `shown_files(root)`, when the caller lists several folders - else git is asked here."""
    folder = resolve_inside(root, rel)
    if not folder.is_dir():
        raise ProjectError(f"not a folder: {rel or '.'}")
    visible = shown_files(root) if shown is ... else shown
    prefix = _rel(root, folder)
    prefix = f"{prefix}/" if prefix else ""
    shown_dirs: set[str] = set()  # sub-folders that hold at least one file git shows
    for visible_path in visible or ():
        if visible_path.startswith(prefix):
            head, slash, _ = visible_path[len(prefix) :].partition("/")
            if slash:
                shown_dirs.add(head)
    entries = []
    with os.scandir(folder) as found:
        for entry in found:
            path = f"{prefix}{entry.name}"
            is_dir = entry.is_dir(follow_symlinks=False)
            if visible is not None:
                if (is_dir and entry.name not in shown_dirs) or (not is_dir and path not in visible):
                    continue
            elif entry.name in NOISE:
                continue
            if is_dir and private(root, Path(entry.path)):  # the hub's data folder in a checkout of LocalChat
                continue
            try:
                size = 0 if is_dir else entry.stat(follow_symlinks=False).st_size
            except OSError:
                size = 0
            secret = not is_dir and is_secret_file(path)  # models never get its content (D10)
            entries.append({"name": entry.name, "path": path, "dir": is_dir, "size": size, "secret": secret})
    entries.sort(key=lambda e: (not e["dir"], e["name"].casefold()))
    return entries


def trees(root: Path, rels: list[str]) -> dict[str, list[dict[str, Any]]]:
    """Several folders' entries with git asked once: the window's tree with its open folders. One that is not there
    (closed on the disk meanwhile), or leads out of the project, is left out."""
    shown = shown_files(root)
    found = {}
    for rel in rels:
        with contextlib.suppress(ProjectError, OSError):
            found[rel] = tree(root, rel, shown=shown)
    return found


def read_file(root: Path, rel: str, max_bytes: int = MAX_READ_BYTES) -> dict[str, Any]:
    """A file's text (UTF-8, else the Windows code page), or a note that it is binary or too big."""
    path = resolve_inside(root, rel)
    if not path.is_file():
        raise ProjectError(f"not a file: {rel}")
    size = path.stat().st_size
    with path.open("rb") as handle:
        data = handle.read(max_bytes)
    truncated = size > len(data)
    result: dict[str, Any] = {"path": _rel(root, path), "size": size, "truncated": truncated,
                              "sha256": "" if truncated else hashlib.sha256(data).hexdigest()}  # fmt: skip
    return {**result, **decoded(data)}


def is_binary(data: bytes) -> bool:
    """Not text: a zero byte near the start - unless a UTF-16 byte order mark says it is text full of zeros."""
    return not data.startswith((b"\xff\xfe", b"\xfe\xff")) and b"\0" in data[:BINARY_SNIFF]


def decoded(data: bytes) -> dict[str, Any]:
    """A file's bytes as text: {binary, text, encoding, eol} - UTF-8, else the Windows code page; also a version the
    history kept (hub/history.py)."""
    if is_binary(data):
        return {"binary": True, "text": "", "encoding": "", "eol": ""}
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text, encoding = data.decode("utf-16", "replace"), "utf-16"
    elif data.startswith(b"\xef\xbb\xbf"):  # the mark itself is not text: nobody should copy it into an edit
        text, encoding = data[3:].decode("utf-8", "replace"), "utf-8 BOM"
    else:
        for encoding in ("utf-8", "cp1251"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            text, encoding = data.decode("utf-8", "replace"), "utf-8"
    return {"binary": False, "text": text, "encoding": encoding, "eol": line_ends(text)}


def line_ends(text: str) -> str:
    """CRLF, LF, both («CRLF+LF») or "" (one line): the viewer and a model are told (D46)."""
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    return "CRLF+LF" if crlf and lf else "CRLF" if crlf else "LF" if lf else ""


# --- git ---


def git_status(root: Path) -> dict[str, Any]:
    """Branch, ahead / behind, and changed files ({path, index, worktree}); `repo: false` outside git."""
    if not is_repo(root):
        return {"repo": False, "branch": "", "ahead": 0, "behind": 0, "changes": []}
    result = git(root, "status", "--porcelain=v1", "--branch", "-z", "--untracked-files=all")
    if result.returncode != 0:
        raise ProjectError("git status failed: " + result.stderr.decode("utf-8", "replace")[:200])
    parts = result.stdout.decode("utf-8", "replace").split("\0")
    branch, ahead, behind, changes = "", 0, 0, []
    i = 0
    while i < len(parts):
        item = parts[i]
        i += 1
        if not item:
            continue
        if item.startswith("## "):
            head = item[3:]
            branch = head.split("...", 1)[0].removeprefix("No commits yet on ")
            if "[" in head:
                for token in head[head.index("[") + 1 : head.rindex("]")].split(", "):
                    word, _, number = token.partition(" ")
                    if word == "ahead":
                        ahead = int(number)
                    elif word == "behind":
                        behind = int(number)
            continue
        code, path = item[:2], item[3:]
        if code[0] in "RC":  # a rename is followed by its old name
            i += 1
        changes.append({"path": path, "index": code[0], "worktree": code[1]})
    return {"repo": True, "branch": branch, "ahead": ahead, "behind": behind, "changes": changes}


def git_log(root: Path, limit: int = 20) -> list[dict[str, str]]:
    """Recent commits: sha, author, when (ISO 8601 - absolute, so the same history always reads the same), subject.
    Nothing outside a repository or before the first commit: git's exit code says so. Nothing on a computer without
    git, or when git does not answer, either (ВО38) - as `is_repo` says «not a repository» there."""
    try:
        result = git(root, "log", f"-n{limit}", "--pretty=format:%h%x1f%an%x1f%aI%x1f%s")
    except OSError, subprocess.TimeoutExpired:
        return []
    if result.returncode != 0:  # not a repository, or no commits yet
        return []
    commits = []
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        sha, author, when, subject = [*line.split("\x1f"), "", "", ""][:4]
        commits.append({"sha": sha, "author": author, "when": when, "subject": subject})
    return commits


def git_diff(root: Path, rel: str = "", *, staged: bool = False, base: str = "") -> dict[str, Any]:
    """The unified diff of the working tree (or the index) against git, for one file or the whole project; with
    `base` (a branch), what the current branch changed since it left it. An untracked file is shown as all new."""
    if not is_repo(root):
        raise ProjectError("not a git repository")
    target = _rel(root, resolve_inside(root, rel)) if rel else ""
    if base and (base.startswith("-") or git(root, "rev-parse", "--verify", "-q", f"{base}^{{commit}}").returncode):
        raise ProjectError(f"no branch or commit {base!r} here")
    args = (["diff", "--no-color", "--no-ext-diff"] + (["--cached"] if staged and not base else [])
            + ([f"{base}...HEAD"] if base else []) + (["--", target] if target else []))  # fmt: skip
    text = git(root, *args).stdout.decode("utf-8", "replace")
    if not text and target and not staged and not base:
        untracked = git(root, "ls-files", "--others", "--exclude-standard", "--", target).stdout.strip()
        if untracked:
            text = git(root, "diff", "--no-color", "--no-index", "--", os.devnull, target).stdout.decode(
                "utf-8", "replace"
            )
    return {"path": target, "staged": staged, "diff": text[:MAX_DIFF_BYTES], "truncated": len(text) > MAX_DIFF_BYTES}
