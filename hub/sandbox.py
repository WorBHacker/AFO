"""The «Песочница» mode of a chat (D17, stage 9.4b): the model writes without asking - into a git worktree of each
attached project, on a branch of its own, never into the project itself. The user then sees the diff and applies it
to the project's working tree, or throws it away.

A worktree starts from the project's last commit (HEAD): changes not committed in the project are not in it. It
lives in `data/worktrees/<chat>/<project>` on the branch `localchat/sandbox-<chat>`; the commit it began from is kept
by the ref `refs/localchat/sandbox/<chat>` (shared by every worktree, safe from git's cleaning) - so what the model
committed there is still its change. The model's reads, writes and commands in that chat see the worktree. A project
that is not a git repository gets no sandbox: writes there are refused with why.

Applying (after the audit, D46) takes the project's own changes into account file by file: three-way, with the
commit both began from, compared and merged in git's own form of the text and written back in the form this computer
checks out (core.autocrlf, .gitattributes) - so Windows line ends are no conflict; a renamed file is a deletion and an
addition; every file is worked out first, and only then is anything written - one that cannot be worked out leaves
the project untouched.
A file changed on both sides at the same place gets conflict marks the user resolves. The worktree, its branch and
its ref go then, as on «Отбросить» - and with the chat, and at the hub's start when the chat is gone. A chat whose
goal is still open keeps it (19.2): the goal goes on there, and a new sandbox would begin without what the user took.

The user may apply only the files ticked (17.1, D51): those go the same way, the others stay in the sandbox, and its
base moves past what went (a commit of the hub's own: the base with those files as the sandbox has them) - so the
sandbox's diff from then on is only what is still to go, and a file applied and changed again brings only its new
change. Of a changed text file, the user may take only some hunks (17.4): they are the hunks of the hub's own writes
(hub/changes.py), worked out in git's form of the text; the part is merged as a whole file would be, and the base
moves to it - the rest of the file waits in the sandbox.

What git does not see (the audit of internal errors, ВО34; the user's word: shown, and taken by a tick): a file the
copy holds and .gitignore hides - an .env the model wrote, what a build left - is in no diff, so it went nowhere and
was removed with the copy, and nobody was told. The copy's changes name such files apart (`hidden`); one the user
ticks is written onto the project as it is (nothing to merge: git keeps no version of it), with the others or
without them; an apply that leaves some behind says how many stayed in the copy or went with it. Packages and caches
(`projects.CACHES`) are not shown: skipping them is meant.
"""

from __future__ import annotations

import contextlib
import ctypes
import dataclasses
import filecmp
import functools
import logging
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

from common.i18n import tr

from . import changes as edits
from . import projects
from .changes import write_atomic
from .projects import Project

log = logging.getLogger(__name__)

GIT_TIMEOUT = 60
DIFF_MAX = 400_000
LOCK_WAITS = (0.3, 0.7, 1.5)  # the user's git (a terminal, VS Code) holding .git/index.lock: tries again, then says
LOCKED = re.compile(r"index\.lock|\.lock'?: File exists|cannot lock ref|Unable to create '[^']*\.lock'", re.I)


class SandboxError(Exception):
    """What the model or the window reads."""


def _run(cwd: Path, *args: str, stdin: bytes | None = None, retry: bool = False,
         env: dict[str, str] | None = None) -> bytes:  # fmt: skip
    """git in `cwd` (projects.git: no prompts, paths as they are); `retry`: a write into the user's repository - a
    lock held by the user's own git is waited out a little."""
    for wait in (*LOCK_WAITS, None) if retry else (None,):
        try:
            done = projects.git(cwd, *args, input=stdin, timeout=GIT_TIMEOUT, env=env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SandboxError(f"git did not run: {exc}") from exc
        if done.returncode == 0:
            return done.stdout
        said = (done.stderr or done.stdout).decode("utf-8", "replace").strip()[:500] or "git failed"
        if wait is None or not LOCKED.search(said):
            raise SandboxError(said)
        time.sleep(wait)
    raise AssertionError("unreachable")


def _git(cwd: Path, *args: str, stdin: bytes | None = None, retry: bool = False,
         env: dict[str, str] | None = None) -> str:  # fmt: skip
    return _run(cwd, *args, stdin=stdin, retry=retry, env=env).decode("utf-8", "replace")


STATUS = {"A": "added", "D": "deleted"}


def is_git(project: Project) -> bool:
    return (project.root / ".git").exists()


def _key(conversation_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", conversation_id)[:12]


def branch_name(conversation_id: str) -> str:
    return "localchat/sandbox-" + _key(conversation_id)


def base_ref(conversation_id: str) -> str:
    return "refs/localchat/sandbox/" + _key(conversation_id)


def place(folder: Path, conversation_id: str, project: Project) -> Path:
    return folder / re.sub(r"[^A-Za-z0-9_-]", "_", conversation_id) / re.sub(r"[^A-Za-z0-9_-]", "_", project.id)


# (the audit of internal errors, ВО35) What stands at a copy's place and is no copy - left by a removal a program
# held, or written into after one - is moved aside under this name, `<name>.gone-<stamp>`; the sweep removes it
GONE = ".gone-"
ANEW = ".new-"  # a copy made beside its place, on its way into it (a program holds a file there)
GONE_WAITS = (0.2, 0.5)  # a file another program holds for a moment (an antivirus, an editor): tried again
_copies: dict[str, threading.RLock] = {}
_copies_known = threading.Lock()


def _one_at_a_time(path: Path) -> threading.RLock:
    """A copy is made and removed by one thread at a time: a folder without `.git` at its place is a leftover to move
    aside - unless another request is making the copy this very moment."""
    with _copies_known:
        return _copies.setdefault(os.path.normcase(str(path)), threading.RLock())


def _remove(path: Path) -> bool:
    """A folder gone, its read-only files too; a link in it goes as a link (shutil.rmtree does not go into a
    junction). False: a program still holds something there."""

    def writable(retry, name, _error):
        if retry in (os.unlink, os.rmdir):  # a read-only file: Windows deletes it once it is writable
            with contextlib.suppress(OSError):
                os.chmod(name, stat.S_IWRITE)
                retry(name)

    shutil.rmtree(path, onexc=writable)
    return not os.path.lexists(path)


def _free(path: Path) -> bool:
    """The copy's place made free of what is no copy: moved aside, kept until the sweep (`orphans`, `_sweep`) - an
    empty folder stays, git makes the copy in it. False: a program holds a file there or works there, and Windows
    lets nobody move such a folder."""
    if not os.path.lexists(path):
        return True
    try:
        if path.is_dir() and not any(path.iterdir()):
            return True
        path.rename(path.with_name(f"{path.name}{GONE}{time.time_ns()}"))
    except OSError:
        return False
    return True


def _clear(path: Path) -> bool:
    """The copy's folder removed when git could not remove it: tried again a little, then moved aside - so that the
    place is free for the next copy. False: a program at work in the copy holds a file; what it holds stays, and
    `ensure` makes the next copy around it."""
    for wait in (0, *GONE_WAITS):
        time.sleep(wait)
        if _remove(path):
            return True
    return _free(path)


def _sweep(root: Path, path: Path) -> None:
    """What earlier removals and tries left beside a copy's place goes when nothing holds it any more (called with
    the copy's lock held: nobody is making a copy there now)."""
    left = [p for p in path.parent.iterdir() if p.name.startswith((path.name + GONE, path.name + ANEW))]
    for folder in left:
        _remove(folder)
    if any(ANEW in p.name for p in left):  # git kept it as a worktree
        with contextlib.suppress(SandboxError):
            _git(root, "worktree", "prune", retry=True)


def _move(source: Path, place_: Path) -> None:
    """Everything in `source` into `place_`, folder by folder; a file a program holds there stays as it is - the
    copy then shows it as changed or new."""
    for entry in list(os.scandir(source)):
        target = place_ / entry.name
        if entry.is_dir(follow_symlinks=False) and target.is_dir():
            _move(Path(entry.path), target)
            continue
        with contextlib.suppress(OSError):
            os.replace(entry.path, target)


def _move_in(root: Path, fresh: Path, path: Path) -> None:
    """A copy made beside its place moves into it - around what a program holds there, since the folder itself cannot
    be moved away - and git is told where its worktree stands now (`git worktree repair`)."""
    try:
        _move(fresh, path)
        if not (path / ".git").is_file():
            raise SandboxError("its .git did not move")
        _git(root, "worktree", "repair", str(path), retry=True)
    except (OSError, SandboxError) as exc:  # no copy there then: the next try begins again
        with contextlib.suppress(OSError):
            (path / ".git").unlink()
        _remove(fresh)
        with contextlib.suppress(SandboxError):
            _git(root, "worktree", "prune", retry=True)
        raise SandboxError(f"a program holds files in the copy's folder, and the copy could not be made around "
                           f"them: {exc}") from exc  # fmt: skip
    _remove(fresh)


def ensure(folder: Path, conversation_id: str, project: Project, start: str = "HEAD") -> Project:
    """The project as the chat's tools see it in the sandbox: the same name and id, its worktree for a root. A new
    one begins at `start` - the project's last commit, or what other tasks left (start_from, 16.2). A folder at its
    place that is no copy (ВО35) is moved aside first; one a program holds cannot be - the copy is made beside it
    and moved in around what is held."""
    if not is_git(project):
        raise SandboxError(f"«{project.name}» is not a git repository: the sandbox needs one - switch the chat to "
                           "«Спрашивать»")  # fmt: skip  # i18n: keep
    path = place(folder, conversation_id, project)
    with _one_at_a_time(path):
        if not (path / ".git").exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            _sweep(project.root, path)
            fresh = path if _free(path) else path.with_name(f"{path.name}{ANEW}{time.time_ns()}")
            branch = branch_name(conversation_id)
            existing = _git(project.root, "branch", "--list", branch).strip()
            if existing:  # a branch left by a worktree that was removed by hand: start it again
                _git(project.root, "worktree", "prune", retry=True)
                _git(project.root, "worktree", "add", str(fresh), branch, retry=True)
            else:
                _git(project.root, "worktree", "add", "-b", branch, str(fresh), start, retry=True)
            if fresh != path:
                _move_in(project.root, fresh, path)
            if not _git(project.root, "for-each-ref", base_ref(conversation_id)).strip():
                _git(project.root, "update-ref", base_ref(conversation_id), _git(path, "rev-parse", "HEAD").strip(),
                     retry=True)  # fmt: skip
        link_packages(project.root, path)
    return dataclasses.replace(project, path=str(path))


# copies not linked to their project's packages again: its git does not ignore node_modules, or the copy's packages
# are its own since a command changed them (own_packages)
_UNLINKED: set[str] = set()


def link_packages(root: Path, path: Path) -> bool:
    """(«Стабилизация», portion 6) A Node project's packages in its copy: `node_modules` is not committed, so the copy
    had none and its checks could not run (61.4); now it is a link (a junction on Windows - no rights needed) to the
    project's own folder, when git ignores it there. What the copy installs lands in the project's packages; removing
    the copy removes the link alone (git and shutil.rmtree do not go into a junction). Whether it is linked now."""
    own, link = root / "node_modules", path / "node_modules"
    if not (root / "package.json").is_file() or not own.is_dir() or os.path.lexists(link) or str(path) in _UNLINKED:
        return link.exists()
    try:
        if projects.git(path, "check-ignore", "-q", "node_modules/", timeout=GIT_TIMEOUT).returncode != 0:
            _UNLINKED.add(str(path))  # not ignored: the link would be a change of the copy, applied - of the project
            return False
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(own), str(link))
        else:
            link.symlink_to(own, target_is_directory=True)
    except OSError, subprocess.SubprocessError:
        return False
    return True


def add_all(path: Path) -> list[str]:
    """`git add -A` of a copy, without its packages' link: git's `node_modules/` ignores a junction (a folder to
    git), not a Mac's symbolic link (a file to git) - the link was a change of the copy there, and applied, the
    project's (the macOS plan, M1.7)."""
    if os.name != "nt" and (path / "node_modules").is_symlink():
        return ["add", "-A", "--", ".", ":(exclude)node_modules"]
    return ["add", "-A"]


# a command that changes a Node project's packages (portion 9, step 8): npm, pnpm and bun's installs, updates and
# removals, yarn's - and a bare `yarn`, which installs
PACKAGES_CHANGED = re.compile(
    r"\b(?:npm|pnpm|bun)(?:\.cmd|\.exe)?['\"]?\s+(?:i|install|add|ci|update|up|upgrade|remove|rm|uninstall|un|"
    r"unlink|r|link|prune|dedupe|rebuild|audit\s+fix)\b"
    r"|\byarn(?:\.cmd)?['\"]?(?:\s+(?:install|add|remove|upgrade|up|import)\b|\s*(?:$|[;&|)]))",
    re.IGNORECASE,
)


def own_packages(path: Path, command: str) -> bool:
    """(portion 9, step 8; DirectorIssues, problem 48, recommendation Ф2) Before a command that changes a Node
    project's packages in a task's copy, the copy's link to the project's node_modules (link_packages) is taken away:
    the command installs into a folder of the copy's own. Through the link real yarn 1.22.22 removed the project's
    packages the copy's package.json did not name, pnpm 12.23.0 wrote its own among them; npm 11.17 takes the link
    away itself (portion 8) - now the hub does it for all. The project's packages stay as they are, before «Принять»
    and after it (node_modules is never committed); the copy has packages again once the command has fetched them, as
    with npm. Only a task's copy (its branch is the sandbox's), only while it is a link; not linked again then. True
    when it was taken away; SandboxError when a program in the copy holds it - the command must not run then."""
    link = path / "node_modules"
    if not PACKAGES_CHANGED.search(command) or not (os.path.isjunction(link) or link.is_symlink()):
        return False
    try:
        branch = projects.git(path, "rev-parse", "--abbrev-ref", "HEAD", timeout=GIT_TIMEOUT).stdout.decode().strip()
    except OSError, subprocess.SubprocessError:
        return False
    if not branch.startswith(branch_name("")):
        return False
    _UNLINKED.add(str(path))  # its packages are its own from now on
    unlink_packages(path)
    if os.path.lexists(link):
        _UNLINKED.discard(str(path))
        raise SandboxError("this copy's node_modules is a link to the project's packages, and a program in the copy "
                           "holds it: the command would change the project's packages - close what holds it, or run "
                           "it after «Принять»")  # fmt: skip  # i18n: keep
    return True


def unlink_packages(path: Path) -> None:
    """The copy's link to its project's packages taken away - the link alone, never what it points at: os.rmdir of
    a junction (or unlink of a symlink) removes the link."""
    link = path / "node_modules"
    try:
        if os.path.isjunction(link):
            os.rmdir(link)
        elif link.is_symlink():
            link.unlink()
    except OSError:
        pass  # held by a program in the copy: git or rmtree removes it with the copy, not going into it


IDENTITY = ("-c", "user.name=AFO", "-c", "user.email=afo@localhost")  # the hub's own commits in its sandboxes


def snapshot(folder: Path, conversation_id: str, project: Project) -> str | None:
    """What the sandbox holds now, as a commit on its own branch (files the model did not commit go into it); None
    when there is no sandbox. Plumbing only - no hooks, no signing, the user's branches untouched (16.2, D50)."""
    path = place(folder, conversation_id, project)
    if not (path / ".git").exists():
        return None
    _git(path, *add_all(path))
    tree = _git(path, "write-tree").strip()
    head = _git(path, "rev-parse", "HEAD").strip()
    if tree == _git(path, "rev-parse", "HEAD^{tree}").strip():
        return head
    commit = _git(path, *IDENTITY, "commit-tree", tree, "-p", head, "-m", "AFO: what the task left").strip()
    _git(path, "update-ref", f"refs/heads/{branch_name(conversation_id)}", commit, head, retry=True)
    return commit


def start_from(project: Project, commits: list[str]) -> tuple[str, list[str]]:
    """Where a task's sandbox starts when it waited for others (16.2, D50): what they left, merged by git
    (merge-tree, nothing checked out); two that changed the same place leave conflict marks there, and those files
    are named - the task sees them and can mend them."""
    head, conflicts = commits[0], []
    for other in commits[1:]:
        try:
            done = projects.git(project.root, "merge-tree", "--write-tree", "--name-only", "--no-messages", head,
                                other, timeout=GIT_TIMEOUT)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise SandboxError(f"git did not run: {exc}") from exc
        if done.returncode not in (0, 1):  # 1: merged, with conflicts
            raise SandboxError((done.stderr or done.stdout).decode("utf-8", "replace").strip()[:500])
        tree, *named = done.stdout.decode("utf-8", "replace").splitlines()
        conflicts += [n for n in named if n]
        head = _git(project.root, *IDENTITY, "commit-tree", tree, "-p", head, "-p", other, "-m",
                    "AFO: what the tasks left").strip()  # fmt: skip
    return head, list(dict.fromkeys(conflicts))


def base_of(path: Path, conversation_id: str) -> str:
    """The commit the sandbox began from; a sandbox made before its ref was kept: where its branch stands."""
    found = _git(path, "for-each-ref", "--format=%(objectname)", base_ref(conversation_id)).strip()
    return found or _git(path, "rev-parse", "HEAD").strip()


def base_tree(folder: Path, conversation_id: str, project: Project) -> str | None:
    """The files the sandbox began with, as a git tree - where a coordinator's task's check diffs from when the hub
    restarted while it worked (61.5); None when there is no sandbox."""
    path = place(folder, conversation_id, project)
    if not (path / ".git").exists():
        return None
    return _git(path, "rev-parse", base_of(path, conversation_id) + "^{tree}").strip()


HIDDEN_MAX = 200  # the files of one folder git ignores are named one by one; a bigger folder is one row
HIDDEN_WALK = 2000  # the files of such a folder compared with the project's, to know it has them all already


def _inside(folder: Path, limit: int | None = None) -> list[str] | None:
    """The files under `folder` (from it, with `/`), packages and caches aside, links not followed; None when there
    are more than `limit`."""
    found = []
    for at, folders, names in os.walk(folder):
        folders[:] = sorted(d for d in folders if d not in projects.CACHES)
        for name in sorted(names):
            if not os.path.islink(os.path.join(at, name)):
                found.append((Path(at) / name).relative_to(folder).as_posix())
            if limit is not None and len(found) > limit:
                return None
    return found


def _same(mine: Path, theirs: Path) -> bool:
    try:
        return (theirs.is_file() and mine.stat().st_size == theirs.stat().st_size
                and filecmp.cmp(mine, theirs, shallow=False))  # fmt: skip
    except OSError:
        return False


def hidden(path: Path, root: Path) -> list[dict[str, Any]]:
    """What the copy at `path` holds that git does not see (.gitignore, the repository's and the user's own
    excludes) and the project at `root` has not as it is (ВО34): each file a row - `replaces` when the project has
    another one there -, a folder of more than HIDDEN_MAX files one row (`folder`). Git names an ignored folder
    without going into it, so a copy's own packages cost nothing here; they and the caches are not rows."""
    listed = _git(path, "ls-files", "--others", "--ignored", "--exclude-standard", "--directory", "-z")
    rows: list[dict[str, Any]] = []
    for name in sorted(n for n in listed.split("\0") if n):
        here = path / name.rstrip("/")
        if any(part in projects.CACHES for part in name.rstrip("/").split("/")) or os.path.islink(here) \
                or os.path.isjunction(here):  # fmt: skip
            continue
        if not name.endswith("/"):
            names = [name]
        elif (inside := _inside(here, HIDDEN_MAX)) is not None:
            names = [name + one for one in inside]
        else:
            compared = _inside(here, HIDDEN_WALK)
            if compared is None or not all(_same(here / one, root / name / one) for one in compared):
                rows.append({"path": name, "status": "hidden", "hunks": [], "folder": True,
                             "replaces": (root / name).is_dir()})  # fmt: skip
            continue
        rows += [{"path": one, "status": "hidden", "hunks": [], "replaces": (root / one).is_file()}
                 for one in names if not _same(path / one, root / one)]  # fmt: skip
    return rows


def ignored(root: Path, name: str) -> bool:
    """Whether git ignores this path of the copy at `root` - what the write tool tells the model (ВО34)."""
    try:
        return projects.git(root, "check-ignore", "-q", "--", name, timeout=GIT_TIMEOUT).returncode == 0
    except OSError, subprocess.SubprocessError:
        return False


def changes(folder: Path, conversation_id: str, project: Project) -> dict[str, Any]:
    """What the model changed there: the files and the diff (new files too), against the commit it began from - and,
    apart, the files git does not see (`hidden`)."""
    path = place(folder, conversation_id, project)
    if not (path / ".git").exists():
        return {"project_id": project.id, "name": project.name, "files": [], "hidden": [], "diff": "",
                "exists": False}  # fmt: skip
    _git(path, *add_all(path))  # new files count too; the index is the sandbox's own
    base = base_of(path, conversation_id)
    names = _git(path, "diff", "--cached", "--name-status", "--no-renames", "-z", base).split("\0")
    files = [{"path": name, "status": STATUS.get(status[:1], "changed")}
             for status, name in zip(names[0::2], names[1::2], strict=False) if status and name]  # fmt: skip
    for f, planned in zip(files, _versions(path, base, files), strict=True):
        f["hunks"] = edits.hunks(planned) if planned is not None else []  # 17.4: none for a binary file
    diff = _git(path, "diff", "--cached", "--no-renames", base)
    return {"project_id": project.id, "name": project.name, "branch": branch_name(conversation_id),
            "files": files, "hidden": hidden(path, project.root), "diff": diff[:DIFF_MAX], "diff_chars": len(diff),
            "exists": True}  # fmt: skip


def _versions(path: Path, base: str, files: list[dict[str, Any]]) -> list[edits.Planned | None]:
    """Each file as the sandbox began (its base) and as it is (its index, after changes() added all), in git's form of
    the text - what its hunks are worked out from (17.4); None for one that is not UTF-8 text or is too big. One git
    for all of them."""
    specs = []
    for f in files:
        specs += [None if f["status"] == "added" else f"{base}:{f['path']}",
                  None if f["status"] == "deleted" else f":{f['path']}"]  # fmt: skip
    blobs = _blobs(path, [s for s in specs if s is not None])
    found = iter(blobs)
    versions = [None if s is None else next(found) for s in specs]
    out = []
    for f, before, after in zip(files, versions[0::2], versions[1::2], strict=True):
        text = all(v is None or (len(v) <= edits.MAX_BYTES and b"\0" not in v and _utf8(v)) for v in (before, after))
        out.append(edits.Planned(f["path"], path / f["path"], before, after or b"") if text else None)
    return out


def _utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _blobs(path: Path, specs: list[str]) -> list[bytes | None]:
    """The objects `specs` name («<commit>:<path>», «:<path>» - the index), read by one `git cat-file --batch`;
    None for one that is missing."""
    if not specs:
        return []
    out = _run(path, "cat-file", "--batch", stdin="".join(f"{s}\n" for s in specs).encode("utf-8"))
    found: list[bytes | None] = []
    at = 0
    for _spec in specs:
        end = out.index(b"\n", at)
        header = out[at:end].split()
        at = end + 1
        if header[-1:] in ([b"missing"], [b"ambiguous"]):  # «<what was asked> missing» - spaces and all
            found.append(None)
            continue
        size = int(header[2])
        found.append(out[at : at + size])
        at += size + 1  # the object, and the newline after it
    return found


def chosen(files: list[dict[str, Any]], only: list[str]) -> list[dict[str, Any]]:
    """The sandbox's files the user ticked (17.1): at least one, and each of them there."""
    if not only:
        raise SandboxError("no file chosen")
    there = {f["path"] for f in files}
    if missing := [name for name in only if name not in there]:
        raise SandboxError("not in the sandbox: " + ", ".join(missing))
    return [f for f in files if f["path"] in set(only)]


def parts(files: list[dict[str, Any]], hunks: dict[str, list[int]]) -> dict[str, list[int]]:
    """The hunks ticked of the files applied (17.4): each file among them, with hunks to choose, at least one ticked,
    each of its own; a file with all of them ticked goes whole (it is not in the result)."""
    by_name = {f["path"]: f for f in files}
    out = {}
    for name, picked in hunks.items():
        if name not in by_name:
            raise SandboxError(f"{name} is not among the files applied")
        total = len(by_name[name].get("hunks") or [])
        if total < 2:
            raise SandboxError(f"{name} has no hunks to choose: it goes whole")
        picked = sorted(set(picked))
        if not picked:
            raise SandboxError(f"no hunk of {name} chosen: untick the file instead")
        if outside := [n for n in picked if not 0 <= n < total]:
            raise SandboxError(f"{name} has {total} hunks, numbered from 0: there is no hunk {outside[0]}")
        if len(picked) < total:
            out[name] = picked
    return out


def apply(folder: Path, conversation_id: str, project: Project, only: list[str] | None = None,
          hunks: dict[str, list[int]] | None = None, *, keep: bool = False) -> dict[str, Any]:  # fmt: skip
    """The sandbox's changes onto the project's working tree - all, or `only` the files ticked (17.1, D51), and of
    a file in `hunks` only those hunks (17.4). What is left (`kept`) stays in the sandbox, past its moved base; with
    nothing left, the sandbox goes - unless `keep` (the chat's goal is still open, 19.2): the goal works on there, with
    what the user took, so the base moves past all of it. All of the files or none (ВО36): one that cannot be read
    or replaced - read-only, open in another program - is a SandboxError in the user's words before anything is
    written, and a write that fails in the middle puts back what was written. What git does not see (ВО34) goes
    only when `only` names it - as it is, over the project's own file of that name; the rows left behind are counted
    in the answer: `hidden_left` in a copy that stays, `hidden_lost` with a copy that goes."""
    found = changes(folder, conversation_id, project)
    unseen = {h["path"]: h for h in found["hidden"]}
    taking = [unseen[name] for name in dict.fromkeys(only or []) if name in unseen]
    if only is None:
        files = found["files"]
    else:
        seen = [name for name in only if name not in unseen]
        files = chosen(found["files"], seen) if seen or not taking else []
    picked = parts(files, hunks or {})

    def said(result: dict[str, Any], stays: bool) -> dict[str, Any]:
        left = len(unseen) - len(taking)
        return result | ({("hidden_left" if stays else "hidden_lost"): left} if left else {})

    if not found["exists"] or not (files or taking):
        if not keep:
            discard(folder, conversation_id, project)
        return said({"applied": [], "conflicts": [], "kept": []}, keep)
    path = place(folder, conversation_id, project)
    base = base_of(path, conversation_id)
    partial = [f for f in files if f["path"] in picked]
    taken = {f["path"]: edits.compose(v, set(picked[f["path"]])).after
             for f, v in zip(partial, _versions(path, base, partial), strict=True) if v is not None}  # fmt: skip
    # every file worked out first: one that cannot be read stops it all before the project is touched
    planned = []
    for f in files:
        try:
            merged = _merge_one(project.root, path, base, f["path"], f["status"], taken.get(f["path"]))
        except OSError as exc:  # the project's file, open in a program that shares it with nobody
            raise SandboxError(_unwritten(f["path"], exc)) from exc
        planned.append((f["path"], *merged))
    unseen_taken = set()
    for row in taking:  # what git does not see: the copy's file as it is
        inside = _inside(path / row["path"]) if row.get("folder") else None
        for name in [row["path"]] if inside is None else [row["path"] + one for one in inside]:
            try:
                planned.append((name, (path / name).read_bytes(), True))
            except OSError as exc:
                raise SandboxError(_unwritten(name, exc)) from exc
            unseen_taken.add(name)
    # and every file looked at before the first write (ВО36): one that cannot be replaced stops it all too
    looked = [(name, _looked_at(project.root, name, data), data) for name, data, _clean in planned]
    # a file git does not see, over the project's own (ВО117): no git, no «Изменения» keeps the old one - kept here
    replaced = _keep_replaced(folder, conversation_id, [(name, found_there[1]) for name, found_there, _data in looked
                                                        if name in unseen_taken and found_there is not None
                                                        and found_there[1] is not None])  # fmt: skip
    _write_all([(name, *found_there, data) for name, found_there, data in looked if found_there is not None])
    kept = [f["path"] for f in found["files"] if f not in files or f["path"] in taken]
    result: dict[str, Any] = {"applied": [name for name, _data, _clean in planned], "kept": kept,
                              "conflicts": [name for name, _data, clean in planned if not clean]}  # fmt: skip
    if replaced is not None:
        result["replaced"] = replaced
    try:
        if kept or keep:
            if files:
                _advance(project, path, conversation_id, base, [f["path"] for f in files], taken)
        else:
            discard(folder, conversation_id, project)
    except SandboxError as exc:  # the files are in the project (ВО70): that is said done, what is left - unfinished
        log.warning("applied to %s, but the copy of %s was not moved on: %s", project.root, conversation_id, exc)
        result["unfinished"] = tr("копию песочницы обновить не вышло — git занят другой программой. Нажмите "
                                  "«Применить» ещё раз чуть позже: перенесённое не повторится")  # fmt: skip
    return said(result, bool(kept or keep))


REPLACED = "replaced"  # data/replaced/<chat>/<when>/<path>: the project's files a hidden one went over (ВО117)


def _keep_replaced(folder: Path, conversation_id: str, files: list[tuple[str, bytes]]) -> dict[str, Any] | None:
    """The project's own files that ticked hidden ones of the copy go over, kept as they are before anything is
    written - beside the copies, in the hub's data folder, never in the project (a kept `.env` there could be
    committed, and a model reads the project): {folder, files}. One that cannot be kept stops it all, in words."""
    if not files:
        return None
    base = folder.parent / REPLACED / re.sub(r"[^A-Za-z0-9_-]", "_", conversation_id)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    where = base / stamp
    number = 1
    while where.exists():
        number += 1
        where = base / f"{stamp}-{number}"
    for name, data in files:
        try:
            target = where / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        except OSError as exc:
            said = tr("прежний файл {name} не сохранился ({error}) — ничего не перенесено", name=name,
                      error=exc.strerror or exc)  # fmt: skip
            raise SandboxError(said) from exc
    return {"folder": str(where), "files": [name for name, _data in files]}


# «Применить» is all or nothing (the audit of internal errors, ВО36): the files were written one after another, and
# one that could not be - read-only, open in another program - left the project half changed, with an error that was
# no SandboxError (HTTP 500)
DELETE, SHARED, OPEN_EXISTING = 0x00010000, 0x00000007, 3  # CreateFileW: the right to delete; share all three
ACCESS_DENIED, SHARING_VIOLATION, LOCK_VIOLATION = 5, 32, 33
HELD_WAITS = (0.05, 0.2, 0.5)  # a file held for a moment is looked at again, as long as changes.write_atomic tries


def _unwritten(name: str, error: OSError) -> str:
    """Why a file did not go onto the project, in words the user reads."""
    if isinstance(error, PermissionError) or getattr(error, "winerror", None) in (SHARING_VIOLATION, LOCK_VIOLATION):
        return tr("файл {name} занят другой программой — ничего не перенесено", name=name)
    return tr("файл {name} не записался: {error} — ничего не перенесено", name=name, error=error.strerror or error)


@functools.cache
def _kernel32() -> Any:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)  # fmt: skip
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel32


def _replaceable(target: Path) -> bool:
    """No other program holds the file so that it cannot be replaced or deleted. Windows replaces a file open
    elsewhere only when that program shares deleting it, and most do not (an editor, Python's own open): opening it
    for writing would succeed there, and the write - a rename over it - would not. So the file is opened with the
    right to delete it, which is what the write needs. Elsewhere than Windows an open file is replaced freely."""
    if os.name != "nt":
        return True
    kernel32 = _kernel32()
    handle = kernel32.CreateFileW(str(target), DELETE, SHARED, None, OPEN_EXISTING, 0, None)
    if handle in (None, wintypes.HANDLE(-1).value):
        return ctypes.get_last_error() not in (ACCESS_DENIED, SHARING_VIOLATION)  # another reason: the write says it
    kernel32.CloseHandle(handle)
    return True


def _looked_at(root: Path, name: str, data: bytes | None) -> tuple[Path, bytes | None] | None:
    """A file of the project before anything is written: where it is and its bytes now - what a write that fails
    later puts back. None: it is as it should be already, nothing to write. SandboxError, in words, when it cannot
    be replaced: read-only, or held by another program."""
    try:
        target = projects.resolve_inside(root, name)
        before = target.read_bytes() if target.is_file() else None
    except projects.ProjectError as exc:
        said = tr("файл {name} не записался: {error} — ничего не перенесено", name=name, error=exc)
        raise SandboxError(said) from exc
    except OSError as exc:
        raise SandboxError(_unwritten(name, exc)) from exc
    if before == data:
        return None
    if before is not None:
        if not os.access(target, os.W_OK):
            raise SandboxError(tr("файл {name} только для чтения — ничего не перенесено", name=name))
        for wait in (*HELD_WAITS, None):  # an antivirus or an editor holds a file for a moment, as write_atomic knows
            if _replaceable(target):
                break
            if wait is None:
                raise SandboxError(tr("файл {name} занят другой программой — ничего не перенесено", name=name))
            time.sleep(wait)
    return target, before


def _write_all(files: list[tuple[str, Path, bytes | None, bytes | None]]) -> None:
    """Each (name, where, its bytes now, its bytes to be; None - no file) written, the whole file or nothing (D46) -
    and all of them or none: a write that fails in the middle (what `_looked_at` could not foresee: a file taken by
    a program since, a file standing where a folder must go) puts back what was written before it."""
    done: list[tuple[str, Path, bytes | None, list[Path]]] = []
    for name, target, before, data in files:
        made = []  # the folders this write makes, the deepest first
        for folder in target.parents:
            if folder.exists():
                break
            made.append(folder)
        try:
            if data is None:
                target.unlink(missing_ok=True)
            else:
                write_atomic(target, data)
        except OSError as exc:  # this file is as it was: only the folders made for it go
            for folder in made:
                with contextlib.suppress(OSError):
                    folder.rmdir()
            stuck = _put_back(done)
            if stuck:
                said = tr("файл {name} не записался: {error}; вернуть прежнее не вышло у: {files}", name=name,
                          error=exc.strerror or exc, files=", ".join(stuck))  # fmt: skip
                raise SandboxError(said) from exc
            raise SandboxError(_unwritten(name, exc)) from exc
        done.append((name, target, before, made))


def _put_back(done: list[tuple[str, Path, bytes | None, list[Path]]]) -> list[str]:
    """What was written, undone - the last first: a file as it was, a new one and the folders made for it away. The
    names of those that could not be put back."""
    stuck = []
    for name, target, before, made in reversed(done):
        try:
            if before is None:
                target.unlink(missing_ok=True)
            else:
                write_atomic(target, before)
        except OSError:
            stuck.append(name)
        for folder in made:
            with contextlib.suppress(OSError):
                folder.rmdir()
    return stuck


def _advance(project: Project, path: Path, conversation_id: str, base: str, names: list[str],
             taken: dict[str, bytes] | None = None) -> None:  # fmt: skip
    """The sandbox's base, moved past the files that went onto the project: the commit it began from, with those
    files as the sandbox's index has them (changes() put everything there) - or, of a file taken in part (17.4), as
    that part is - built in an index of its own, so the sandbox's index, the user's and their branches stay as they
    are."""
    staged = {}
    for entry in _git(path, "ls-files", "-s", "-z").split("\0"):
        if entry:
            info, name = entry.split("\t", 1)
            staged[name] = info.split()  # mode, object, stage
    for name, data in (taken or {}).items():
        staged[name] = [staged[name][0], _git(path, "hash-object", "-w", "--no-filters", "--stdin", stdin=data).strip()]
    gone = "0" * len(base)  # mode 0 takes a path out of the index
    lines = [f"{staged[n][0]} {staged[n][1]}\t{n}" if n in staged else f"0 {gone}\t{n}" for n in names]
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        _git(path, "read-tree", base, env=env)
        _git(path, "update-index", "-z", "--index-info", stdin="\0".join([*lines, ""]).encode("utf-8"), env=env)
        tree = _git(path, "write-tree", env=env).strip()
    commit = _git(path, *IDENTITY, "commit-tree", tree, "-p", base, "-m", "AFO: applied to the project").strip()
    _git(project.root, "update-ref", base_ref(conversation_id), commit, retry=True)


def _clean(root: Path, name: str, data: bytes) -> bytes:
    """The bytes as git keeps them for this path (core.autocrlf, .gitattributes): a file saved with CRLF and the
    same file with LF are one to git - so they are to the merge."""
    blob = _git(root, "hash-object", "-w", "--stdin", f"--path={name}", stdin=data).strip()
    return _run(root, "cat-file", "blob", blob)


def _smudge(root: Path, name: str, data: bytes) -> bytes:
    """The other way: git's bytes as checkout puts them on disk here for this path."""
    blob = _git(root, "hash-object", "-w", "--no-filters", "--stdin", stdin=data).strip()
    return _run(root, "cat-file", "--filters", f"--path={name}", blob)


def _merge_one(root: Path, sandbox: Path, base_rev: str, name: str, status: str,
               part: bytes | None = None) -> tuple[bytes | None, bool]:  # fmt: skip
    """One file of the sandbox as the project's working tree should have it, the project's own changes kept: a
    three-way merge with the commit both began from, done in git's own form of the text and put back in the form
    this computer checks out (core.autocrlf, .gitattributes - Windows line ends are no conflict, D46). (bytes, or None
    for a file to delete; False when both changed the same place - the bytes then hold conflict marks, or (a binary
    one, or deleted on one side and changed on the other) are the project's as they are). `part`: the file as the
    hunks ticked make it (17.4), in git's form - merged in place of the sandbox's whole file."""
    target = root / name
    mine = target.read_bytes() if target.is_file() else None
    if part is not None:
        theirs = _smudge(root, name, part)
    else:
        theirs = None if status == "deleted" else (sandbox / name).read_bytes()
    base = None if status == "added" else _run(root, "cat-file", "blob", f"{base_rev}:{name}")
    mine_kept = None if mine is None else _clean(root, name, mine)
    if mine_kept == base:  # the project did not touch it: the sandbox's file as it is
        return theirs, True
    if mine_kept == (None if theirs is None else _clean(root, name, theirs)):  # both did the same
        return mine, True
    if mine is None or theirs is None or b"\0" in mine + (base or b"") + theirs:
        return mine, False  # deleted on one side and changed on the other, or binary: the user decides
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for label, data in (("mine", mine_kept), ("base", base or b""), ("theirs", _clean(root, name, theirs))):
            files.append(Path(tmp) / label)
            files[-1].write_bytes(data or b"")
        marks = ["-L", tr("проект"), "-L", tr("начало"), "-L", tr("песочница")]  # what a conflict's lines say
        done = subprocess.run(["git", "merge-file", "-p", *marks,
                               *map(str, files)], capture_output=True, timeout=GIT_TIMEOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # fmt: skip
    if done.returncode < 0 or done.returncode > 127:
        raise SandboxError(done.stderr.decode("utf-8", "replace")[:300] or "git merge-file failed")
    return _smudge(root, name, done.stdout), done.returncode == 0


def discard(folder: Path, conversation_id: str, project: Project) -> None:
    """The copy, its branch and its ref go. What git could not remove (a program holds a file in the copy, ВО35) is
    removed by hand, tried again and moved aside (`_clear`); what stays even then, `ensure` makes the next copy
    around."""
    path = place(folder, conversation_id, project)
    with _one_at_a_time(path):
        if path.exists():
            unlink_packages(path)  # git 2.55 leaves a junction where it was, the copy's folder with it (portion 6)
            try:
                _git(project.root, "worktree", "remove", "--force", str(path), retry=True)
            except SandboxError:
                _clear(path)
                _git(project.root, "worktree", "prune", retry=True)
        if not is_git(project):
            return
        if _git(project.root, "branch", "--list", branch_name(conversation_id)).strip():
            _git(project.root, "branch", "-D", branch_name(conversation_id), retry=True)
        if _git(project.root, "for-each-ref", base_ref(conversation_id)).strip():
            _git(project.root, "update-ref", "-d", base_ref(conversation_id), retry=True)


def orphans(folder: Path, live: set[str], by_id: dict[str, Project]) -> list[str]:
    """The sandboxes whose chat is gone (deleted while the hub was off, or before sandboxes went with their chat):
    their worktrees, branches and refs removed. Returns what went, as «<chat>/<project>». What was moved aside from
    a copy's place (GONE, ВО35) goes too, of every chat, once nothing holds it."""
    gone = []
    if not folder.is_dir():
        return gone
    for chat in folder.iterdir():
        if not chat.is_dir():
            continue
        alive = chat.name in live  # a copy on its way in (ANEW) is its chat's own while the chat lives: `_sweep`
        for left in [p for p in chat.iterdir() if GONE in p.name or (ANEW in p.name and not alive)]:
            _remove(left)
        if alive:
            continue
        for kept in [p for p in chat.iterdir() if p.is_dir() and GONE not in p.name and ANEW not in p.name]:
            project = by_id.get(kept.name)
            try:
                if project is not None:
                    discard(folder, chat.name, project)
                else:  # its project is gone too: only the folder is left to remove
                    shutil.rmtree(kept, ignore_errors=True)
                gone.append(f"{chat.name}/{kept.name}")
            except SandboxError:
                continue  # the user's git busy: the next start tries again
        if not any(chat.iterdir()):
            chat.rmdir()
    return gone
