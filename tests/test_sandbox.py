"""«Песочница» (D17, stage 9.4b): in this mode the model writes without asking - into a git worktree of the project
on a branch of its own; the project stays as it was until the user applies the diff, or throws it away."""

import contextlib
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from hub import sandbox as sb
from hub.projects import Project
from tests.conftest import run_git
from tests.test_changes import edit, finished, new_chat, say, setup_chat, wait
from tests.test_tools import hub  # noqa: F401 - the hub fixture


def project_of(root, pid="p1"):
    return Project(pid, "proj", str(root), "", True, "", "")


def named(found):
    """The sandbox's files by path and status - each carries its hunks too (17.4)."""
    return [{"path": f["path"], "status": f["status"]} for f in found["files"]]


def test_a_worktree_its_diff_and_applying_it(repo, tmp_path):
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-1", project)
    assert inside.name == "proj" and inside.root == sb.place(folder, "conv-1", project)
    assert (inside.root / "src" / "app.py").read_text(encoding="utf-8") == "print('hi')\n"  # from the last commit
    assert not (inside.root / "notes.txt").exists()  # the project's uncommitted files are not there
    (inside.root / "README.md").write_text("# Проект\n\nОписание.\n", encoding="utf-8", newline="\n")
    (inside.root / "docs.md").write_text("# Доки\n", encoding="utf-8", newline="\n")
    found = sb.changes(folder, "conv-1", project)
    assert named(found) == [{"path": "README.md", "status": "changed"}, {"path": "docs.md", "status": "added"}]
    assert "+Описание." in found["diff"] and found["branch"] == "localchat/sandbox-conv1"
    assert sb.ensure(folder, "conv-1", project).root == inside.root  # the same sandbox the next time
    done = sb.apply(folder, "conv-1", project)
    assert done == {"applied": ["README.md", "docs.md"], "conflicts": [], "kept": []}
    assert (repo / "docs.md").exists() and (repo / "notes.txt").exists()  # the project's own changes stay
    assert (repo / "README.md").read_text(encoding="utf-8").endswith("Описание.\n")
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").endswith("print('new line')\n")
    branches = subprocess.run(["git", "-C", str(repo), "branch", "--list"], capture_output=True, text=True).stdout
    assert not inside.root.exists() and "sandbox" not in branches


def test_a_conflict_and_throwing_away(repo, tmp_path):
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-2", project)
    (inside.root / "README.md").write_text("# Песочница\n", encoding="utf-8", newline="\n")
    (repo / "README.md").write_text("# Проект, правка человека\n", encoding="utf-8", newline="\n")
    done = sb.apply(folder, "conv-2", project)
    readme = (repo / "README.md").read_text(encoding="utf-8")
    assert done["conflicts"] == ["README.md"] and "<<<<<<< проект" in readme and ">>>>>>> песочница" in readme
    inside = sb.ensure(folder, "conv-3", project)
    (inside.root / "src" / "app.py").write_text("x\n", encoding="utf-8")
    sb.discard(folder, "conv-3", project)
    assert not inside.root.exists() and (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print")
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(sb.SandboxError, match="not a git repository"):
        sb.ensure(folder, "conv-4", project_of(plain, "p2"))


def test_a_sandbox_chat(hub, repo):  # noqa: F811
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "the user's own work, committed")
    read = {"id": "r1", "name": "read_file", "input": {"project": "proj", "path": "src/app.py"}}
    pid, conv, _provider = setup_chat(hub, repo, [[{"id": "w1", "name": "edit_file", "input": edit()}], [read]],
                                     mode="sandbox")  # fmt: skip
    say(hub, conv)
    messages = finished(hub, conv)
    results = [m["content"][0] for m in messages if m["role"] == "tool"]
    assert results[0]["error"] is False and "in the sandbox" in results[0]["output"]
    assert "print('привет')" in results[1]["output"]  # its own reads see its writes
    assert hub.get("/v1/approvals").json()["approvals"] == []  # nothing was asked
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('hi')")  # the project: as it was
    assert hub.get(f"/v1/projects/{pid}/changes").json()["changes"] == []  # not a project change (yet)
    shown = hub.get(f"/v1/conversations/{conv}/sandbox").json()["projects"]
    assert named(shown[0]) == [{"path": "src/app.py", "status": "changed"}] and "+print('привет')" in shown[0]["diff"]
    assert hub.post(f"/v1/conversations/{conv}/sandbox/{pid}/apply").json()["applied"] == ["src/app.py"]
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('привет')")
    assert hub.get(f"/v1/conversations/{conv}/sandbox").json()["projects"][0]["files"] == []
    feed = [e["type"] for e in hub.get("/v1/feed", params={"types": "sandbox.*"}).json()["events"]]
    assert feed == ["sandbox.applied", "sandbox.changed"]
    assert hub.post(f"/v1/conversations/{conv}/sandbox/nope/discard").status_code == 404


def test_a_sandbox_chat_applies_the_files_ticked(hub, repo):  # noqa: F811
    """17.1 (D51): «Применить выбранные» - the window sends the files; a file that is not there is refused (409)."""
    other = {"id": "w2", "name": "write_file", "input": {"project": "proj", "path": "docs/new.md", "content": "# Н\n"}}
    pid, conv, _provider = setup_chat(hub, repo, [[{"id": "w1", "name": "edit_file", "input": edit()}, other]],
                                     mode="sandbox")  # fmt: skip
    say(hub, conv)
    finished(hub, conv)
    url = f"/v1/conversations/{conv}/sandbox/{pid}/apply"
    assert hub.post(url, json={"files": ["nope.md"]}).status_code == 409
    done = hub.post(url, json={"files": ["docs/new.md"]}).json()
    assert done == {"applied": ["docs/new.md"], "conflicts": [], "kept": ["src/app.py"]}
    assert (repo / "docs" / "new.md").exists() and (repo / "src" / "app.py").read_text(encoding="utf-8").startswith(
        "print('hi')")  # fmt: skip
    shown = hub.get(f"/v1/conversations/{conv}/sandbox").json()["projects"][0]
    assert named(shown) == [{"path": "src/app.py", "status": "changed"}]
    event = hub.get("/v1/feed", params={"types": "sandbox.applied"}).json()["events"][0]
    assert event["payload"]["kept"] == ["src/app.py"]
    assert hub.post(url).json()["applied"] == ["src/app.py"]  # no body: everything left


def test_a_sandbox_chat_applies_the_hunks_ticked(hub, repo):  # noqa: F811
    """17.4 (D51): `hunks` with the apply - a file's hunks by their index, as the sandbox's changes list them."""
    write(repo, "conf.py", "".join("x = 1\n" if n in (1, 20, 40) else f"# {n}\n" for n in range(1, 41)))
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "conf")
    every = {"id": "w1", "name": "edit_file", "input": edit(path="conf.py", old="x = 1", new="x = 2", replace_all=True)}
    pid, conv, _provider = setup_chat(hub, repo, [[every]], mode="sandbox")
    say(hub, conv)
    finished(hub, conv)
    (shown,) = hub.get(f"/v1/conversations/{conv}/sandbox").json()["projects"]
    assert [len(f["hunks"]) for f in shown["files"]] == [3]
    url = f"/v1/conversations/{conv}/sandbox/{pid}/apply"
    assert hub.post(url, json={"hunks": {"conf.py": [7]}}).status_code == 409
    done = hub.post(url, json={"hunks": {"conf.py": [1]}}).json()
    assert done == {"applied": ["conf.py"], "conflicts": [], "kept": ["conf.py"]}
    lines = (repo / "conf.py").read_text(encoding="utf-8").splitlines()
    assert (lines[0], lines[19], lines[39]) == ("x = 1", "x = 2", "x = 1")


def test_a_sandbox_without_git(hub, tmp_path):  # noqa: F811
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "a.txt").write_text("a\n", encoding="utf-8")
    write = {"id": "w1", "name": "write_file", "input": {"project": "plain", "path": "b.txt", "content": "b\n"}}
    _pid, conv, _provider = setup_chat(hub, plain, [[write]], mode="sandbox")
    say(hub, conv)
    result = next(m for m in finished(hub, conv) if m["role"] == "tool")["content"][0]
    assert result["error"] is True and "not a git repository" in result["output"] and not (plain / "b.txt").exists()


def test_a_chat_takes_its_sandbox_with_it_and_a_failed_one_does_nothing(hub, repo, monkeypatch):  # noqa: F811
    """The audit (D46): deleting a chat removes its sandbox (worktree, branch, ref); a sandbox git could not make
    does not hand the model the project itself - its write and command are refused with why."""
    write = {"id": "w1", "name": "edit_file", "input": edit()}
    pid, conv, provider = setup_chat(hub, repo, [[write]], mode="sandbox")
    say(hub, conv)
    finished(hub, conv)
    folder = hub.app.state.chat.sandboxes
    kept = sb.place(folder, conv, project_of(repo, pid))
    assert kept.exists()
    assert hub.delete(f"/v1/conversations/{conv}").status_code == 204
    branches = subprocess.run(["git", "-C", str(repo), "branch", "--list"], capture_output=True, text=True).stdout
    assert not kept.exists() and "sandbox" not in branches

    def cannot(*_args, **_kwargs):
        raise sb.SandboxError("fatal: Unable to create '.git/index.lock': File exists.")

    monkeypatch.setattr(sb, "ensure", cannot)
    run = {"id": "c1", "name": "run_command", "input": {"project": "proj", "command": "echo x > made.txt"}}
    provider.steps += [[write], [run]]
    other = new_chat(hub, pid, "sandbox")
    say(hub, other)
    results = [m["content"][0] for m in finished(hub, other) if m["role"] == "tool"]
    assert all(r["error"] and "sandbox copy of «proj» could not be made" in r["output"] for r in results)
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").startswith("print('hi')")  # untouched
    assert not (repo / "made.txt").exists() and hub.get("/v1/approvals").json()["approvals"] == []


def test_what_the_audit_found_names_renames_and_windows_line_ends(repo, tmp_path):
    """The audit (D46): a file with Cyrillic or a space in its name, a renamed file, a project that checks files out
    with CRLF (core.autocrlf=true, as Git for Windows sets it) - applied without a false conflict; what the model
    committed in the sandbox is still its change."""
    run_git(repo, "config", "core.autocrlf", "true")
    (repo / "отчёт за год.txt").write_text("первая\nвторая\n", encoding="utf-8", newline="\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "report")
    (repo / "отчёт за год.txt").write_text("первая\r\nвторая\r\n", encoding="utf-8", newline="")  # as checkout has it
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-5", project)
    report = inside.root / "отчёт за год.txt"
    report.write_bytes(report.read_bytes().replace("вторая".encode(), "вторая, правка модели".encode()))
    (inside.root / "README.md").rename(inside.root / "ПРОЧТИ.md")
    run_git(inside.root, "add", "-A")
    run_git(inside.root, "commit", "-q", "-m", "the model committed")  # its change all the same
    found = sb.changes(folder, "conv-5", project)
    assert sorted((f["path"], f["status"]) for f in found["files"]) == [
        ("README.md", "deleted"), ("ПРОЧТИ.md", "added"), ("отчёт за год.txt", "changed")]  # fmt: skip
    done = sb.apply(folder, "conv-5", project)
    assert done["conflicts"] == [] and sorted(done["applied"]) == ["README.md", "ПРОЧТИ.md", "отчёт за год.txt"]
    assert (repo / "отчёт за год.txt").read_text(encoding="utf-8").splitlines() == ["первая", "вторая, правка модели"]
    assert not (repo / "README.md").exists() and (repo / "ПРОЧТИ.md").read_text(encoding="utf-8").startswith("# ")
    refs = subprocess.run(["git", "-C", str(repo), "for-each-ref", "refs/localchat"], capture_output=True, text=True)
    assert refs.stdout == ""  # the sandbox's base went with it


def test_nothing_is_written_until_every_file_is_worked_out(repo, tmp_path, monkeypatch):
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-6", project)
    (inside.root / "README.md").write_text("# Новое\n", encoding="utf-8", newline="\n")
    (inside.root / "src" / "app.py").write_text("print('x')\n", encoding="utf-8", newline="\n")
    merge = sb._merge_one

    def second_fails(root, sandbox, base, name, status, part=None):
        if name == "src/app.py":
            raise sb.SandboxError("git could not read it")
        return merge(root, sandbox, base, name, status, part)

    monkeypatch.setattr(sb, "_merge_one", second_fails)
    with pytest.raises(sb.SandboxError, match="could not read"):
        sb.apply(folder, "conv-6", project)
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n"  # the first file was not written either
    assert inside.root.exists()  # the sandbox stays: the user may try again


def refs(repo):
    return subprocess.run(["git", "-C", str(repo), "for-each-ref", "refs/localchat"], capture_output=True,
                          text=True).stdout  # fmt: skip


def test_only_the_files_chosen_go_and_the_rest_stay_in_the_sandbox(repo, tmp_path):
    """17.1 (D51): the user ticks the files to apply; those go onto the project, the others stay in the sandbox for
    later - and the sandbox's diff from then on is only what is still to go, so a file applied and then changed again
    by the model brings only its new change."""
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-7", project)
    write(inside.root, "README.md", "# Проект\n\nОписание.\n")
    (inside.root / "доки").mkdir()
    write(inside.root, "доки/план за год.md", "# План\n")
    (inside.root / ".gitignore").unlink()
    with pytest.raises(sb.SandboxError, match=r"not in the sandbox: nope\.txt"):
        sb.apply(folder, "conv-7", project, only=["README.md", "nope.txt"])
    with pytest.raises(sb.SandboxError, match="no file chosen"):
        sb.apply(folder, "conv-7", project, only=[])
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n"  # neither touched the project

    done = sb.apply(folder, "conv-7", project, only=["README.md", ".gitignore"])
    assert done == {"applied": [".gitignore", "README.md"], "conflicts": [], "kept": ["доки/план за год.md"]}
    assert (repo / "README.md").read_text(encoding="utf-8").endswith("Описание.\n")
    assert not (repo / ".gitignore").exists()
    assert not (repo / "доки").exists() and inside.root.exists()  # the rest waits in the sandbox
    assert named(sb.changes(folder, "conv-7", project)) == [{"path": "доки/план за год.md", "status": "added"}]

    write(inside.root, "README.md", "# Проект\n\nОписание.\n\nЕщё абзац.\n")  # the model goes on with an applied file
    write(repo, "README.md", "# Проект, правка человека\n\nОписание.\n")  # and the user with the project's
    found = sb.changes(folder, "conv-7", project)
    assert [f["path"] for f in found["files"]] == ["README.md", "доки/план за год.md"]
    assert "+Ещё абзац." in found["diff"] and "+Описание." not in found["diff"]  # only what is new since
    done = sb.apply(folder, "conv-7", project)
    assert done["conflicts"] == [] and done["kept"] == []
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект, правка человека\n\nОписание.\n\nЕщё абзац.\n"
    assert (repo / "доки" / "план за год.md").exists() and not inside.root.exists() and refs(repo) == ""


LINES = [f"строка {n}" for n in range(1, 41)]


def test_the_hunks_ticked_go_and_the_rest_waits_in_the_sandbox(repo, tmp_path):
    """17.4 (D51): a changed text file's hunks - as the hub's own writes have them - come with the sandbox's changes;
    the user takes some: the project gets those, merged with its own changes as a whole file would be; the rest
    stays in the sandbox, its base past what went, so its diff is only the rest. A project checking files out with
    CRLF (core.autocrlf) gets them so."""
    run_git(repo, "config", "core.autocrlf", "true")
    write(repo, "long.txt", "\n".join(LINES) + "\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "long")
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-9", project)
    model = [line + ", правка" if line == "строка 10" else line for line in LINES if line != "строка 20"]
    model.insert(model.index("строка 38") + 1, "новая")  # a change, a deletion, an addition
    write(inside.root, "long.txt", "\n".join(model) + "\n")
    write(inside.root, "README.md", "# Новое\n")  # one hunk only: it goes whole
    found = {f["path"]: f for f in sb.changes(folder, "conv-9", project)["files"]}
    assert [h["index"] for h in found["long.txt"]["hunks"]] == [0, 1, 2]
    assert "-строка 20\n" in found["long.txt"]["hunks"][1]["text"] and len(found["README.md"]["hunks"]) == 1
    wrong = (({"long.txt": [5]}, None, "there is no hunk 5"), ({"long.txt": []}, None, "no hunk of long.txt chosen"),
             ({"README.md": [0]}, None, "README.md has no hunks to choose"),
             ({"long.txt": [0]}, ["README.md"], "long.txt is not among the files applied"))  # fmt: skip
    for hunks, only, said in wrong:
        with pytest.raises(sb.SandboxError, match=said):
            sb.apply(folder, "conv-9", project, only=only, hunks=hunks)
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n"  # none of them touched the project

    write(repo, "long.txt", "\n".join(line + ", человек" if line == "строка 30" else line for line in LINES) + "\n")
    done = sb.apply(folder, "conv-9", project, hunks={"long.txt": [2, 0]})
    assert done == {"applied": ["README.md", "long.txt"], "conflicts": [], "kept": ["long.txt"]}
    text = (repo / "long.txt").read_text(encoding="utf-8").splitlines()
    assert "строка 10, правка" in text and "строка 20" in text and "новая" in text and "строка 30, человек" in text
    data = (repo / "long.txt").read_bytes()
    assert data.count(b"\r\n") == data.count(b"\n") == len(text)  # as checkout puts it here: CRLF
    left = sb.changes(folder, "conv-9", project)["files"]
    assert [(f["path"], len(f["hunks"])) for f in left] == [("long.txt", 1)]
    assert "-строка 20\n" in left[0]["hunks"][0]["text"]  # only what is still to go
    assert sb.apply(folder, "conv-9", project)["kept"] == []
    text = (repo / "long.txt").read_text(encoding="utf-8").splitlines()
    assert "строка 20" not in text and "строка 30, человек" in text and "новая" in text
    assert not inside.root.exists() and refs(repo) == ""


def test_blobs_are_read_by_one_git_and_a_missing_one_is_none(repo):
    """A missing object's line is «<what was asked> missing» - its name may hold spaces."""
    found = sb._blobs(repo, ["HEAD:нет такого файла.txt", "HEAD:README.md", "HEAD:src/app.py"])
    assert found == [None, "# Проект\n".encode(), b"print('hi')\n"]


def test_applying_the_last_files_chosen_takes_the_sandbox_away(repo, tmp_path):
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-8", project)
    write(inside.root, "README.md", "# Новое\n")
    run_git(inside.root, "add", "-A")
    run_git(inside.root, "commit", "-q", "-m", "the model committed")  # its commit does not hide the change
    assert sb.apply(folder, "conv-8", project, only=["README.md"]) == {"applied": ["README.md"], "conflicts": [],
                                                                       "kept": []}  # fmt: skip
    assert not inside.root.exists() and refs(repo) == ""


def test_a_sandbox_kept_for_its_goal_moves_past_all_that_went(repo, tmp_path):
    """19.2: a chat whose goal is still open keeps its sandbox when the user applies all of it - the goal works on
    there, with what the user took (not committed in the project); its diff is only what comes after."""
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-10", project)
    write(inside.root, "a.txt", "a\n")
    assert sb.apply(folder, "conv-10", project, keep=True) == {"applied": ["a.txt"], "conflicts": [], "kept": []}
    assert (repo / "a.txt").exists() and (inside.root / "a.txt").exists() and "sandbox/conv10" in refs(repo)
    assert sb.changes(folder, "conv-10", project)["files"] == []
    write(inside.root, "a.txt", "a\nb\n")
    found = sb.changes(folder, "conv-10", project)
    assert named(found) == [{"path": "a.txt", "status": "changed"}]
    assert "+b" in found["diff"] and "+a" not in found["diff"]  # only what came after
    assert sb.apply(folder, "conv-10", project, keep=True)["applied"] == ["a.txt"]
    assert (repo / "a.txt").read_text(encoding="utf-8") == "a\nb\n" and inside.root.exists()
    assert sb.apply(folder, "conv-10", project, keep=True)["applied"] == []  # nothing to go: it stays all the same
    assert inside.root.exists()
    sb.apply(folder, "conv-10", project)  # the goal is over: nothing to go, and the sandbox goes
    assert not inside.root.exists() and refs(repo) == ""


def test_sandboxes_of_chats_that_are_gone_are_swept(repo, tmp_path):
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    kept, gone = sb.ensure(folder, "keep1", project), sb.ensure(folder, "gone1", project)
    assert sb.orphans(folder, {"keep1"}, {project.id: project}) == ["gone1/p1"]
    assert kept.root.exists() and not gone.root.exists()
    branches = subprocess.run(["git", "-C", str(repo), "branch", "--list"], capture_output=True, text=True).stdout
    assert "sandbox-keep1" in branches and "sandbox-gone1" not in branches


def write(root, name, text):
    (root / name).write_text(text, encoding="utf-8", newline="\n")


def test_a_sandbox_that_starts_from_what_others_left(repo, tmp_path):
    """16.2 (D50): a task that waited for others starts from what they left in their sandboxes (not committed there:
    a snapshot), merged; its own diff is only its own - so applying them one after another has no conflict."""
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "second")
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    assert sb.snapshot(folder, "task-a", project) is None  # no sandbox, nothing to start from
    a = sb.ensure(folder, "task-a", project)
    write(a.root, "src/app.py", "print('hi')\nprint('new line')\nprint('a')\n")
    c = sb.ensure(folder, "task-c", project)
    write(c.root, "README.md", "# Проект\n\nC.\n")
    start, conflicts = sb.start_from(project, [sb.snapshot(folder, "task-a", project),
                                               sb.snapshot(folder, "task-c", project)])  # fmt: skip
    assert conflicts == []
    b = sb.ensure(folder, "task-b", project, start=start)
    assert (b.root / "src" / "app.py").read_text(encoding="utf-8").endswith("print('a')\n")
    assert (b.root / "README.md").read_text(encoding="utf-8") == "# Проект\n\nC.\n"
    write(b.root, "src/app.py", "print('hi')\nprint('new line')\nprint('a')\nprint('b')\n")
    assert named(sb.changes(folder, "task-b", project)) == [{"path": "src/app.py", "status": "changed"}]
    assert named(sb.changes(folder, "task-a", project)) == [{"path": "src/app.py", "status": "changed"}]
    for task in ("task-a", "task-c", "task-b"):  # in the order they ran
        assert sb.apply(folder, task, project)["conflicts"] == [], task
    assert (repo / "src" / "app.py").read_text(encoding="utf-8").endswith("print('a')\nprint('b')\n")
    assert (repo / "README.md").read_text(encoding="utf-8") == "# Проект\n\nC.\n"
    status = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True).stdout
    assert "src/app.py" in status and "README.md" in status  # in the working tree, for the user to commit


def test_tasks_that_changed_the_same_place_hand_over_a_conflict(repo, tmp_path):
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    for task, said in (("task-a", "A"), ("task-c", "C")):
        write(sb.ensure(folder, task, project).root, "README.md", f"# {said}\n")
    start, conflicts = sb.start_from(project, [sb.snapshot(folder, "task-a", project),
                                               sb.snapshot(folder, "task-c", project)])  # fmt: skip
    assert conflicts == ["README.md"]
    b = sb.ensure(folder, "task-b", project, start=start)
    text = (b.root / "README.md").read_text(encoding="utf-8")
    assert "<<<<<<<" in text and "# A" in text and "# C" in text  # the task after them sees it and can mend it
    one, none = sb.start_from(project, [sb.snapshot(folder, "task-a", project)])
    assert none == [] and one == sb.snapshot(folder, "task-a", project)


def test_a_lock_of_the_users_git_is_waited_out(repo, monkeypatch):
    """The user's git (a terminal, VS Code) holds .git/index.lock: the hub's own write tries again a little, then
    says it in plain words (common/plain_errors.py)."""
    from common.plain_errors import explain
    from hub import projects

    real, calls = projects.git, []
    locked = b"fatal: Unable to create '.git/index.lock': File exists."

    def busy_twice(root, *args, **kwargs):
        calls.append(args)
        if len(calls) <= 2:
            return subprocess.CompletedProcess(args, 128, b"", locked)
        return real(root, *args, **kwargs)

    monkeypatch.setattr(sb, "LOCK_WAITS", (0, 0, 0))
    monkeypatch.setattr(projects, "git", busy_twice)
    assert "main" in sb._git(repo, "branch", "--list", retry=True) and len(calls) == 3  # the third try went through
    calls.clear()
    monkeypatch.setattr(projects, "git", lambda *a, **k: subprocess.CompletedProcess(a, 128, b"", b"cannot lock ref"))
    with pytest.raises(sb.SandboxError) as caught:
        sb._git(repo, "branch", "-D", "x", retry=True)
    assert explain(str(caught.value))[0] == "Git занят другой программой"


def test_files_written_with_the_copy_not_moved_on_are_said_done_not_refused(repo, tmp_path, monkeypatch):
    """The audit of internal errors, ВО70: «Применить» wrote the project's files, and then git refused to move the
    copy's base (the person's git holding its ref - an automatic `gc`, VS Code): the answer was 409 «ничего не
    перенесено»-like, though the files were in the project, and no `sandbox.applied` went. Now the files' part is
    said done, with what is left unfinished, and a second «Применить» finishes it."""
    from app.ui.sandbox_view import applied_text

    folder, project = tmp_path / "worktrees", project_of(repo)
    inside = sb.ensure(folder, "conv-l", project).root
    write(inside, "a.md", "a\n")
    write(inside, "b.md", "b\n")
    monkeypatch.setattr(sb, "LOCK_WAITS", (0, 0, 0))
    lock = repo / ".git" / (sb.base_ref("conv-l") + ".lock")  # the person's git at work on that ref
    lock.parent.mkdir(parents=True, exist_ok=True)
    lock.write_bytes(b"")
    done = sb.apply(folder, "conv-l", project, only=["a.md"])  # the old code: SandboxError, a.md already written
    assert (repo / "a.md").read_text(encoding="utf-8") == "a\n"
    assert done["applied"] == ["a.md"] and done["kept"] == ["b.md"] and "git" in done["unfinished"], done
    assert done["unfinished"] in applied_text(done)  # the window says it beside what went
    lock.unlink()
    again = sb.apply(folder, "conv-l", project, only=["a.md"])  # the second press finishes what was left
    assert "unfinished" not in again and again["kept"] == ["b.md"]
    assert named(sb.changes(folder, "conv-l", project)) == [{"path": "b.md", "status": "added"}]


def test_a_hidden_file_that_replaces_the_projects_leaves_the_old_one_kept(repo, tmp_path):
    """The audit of internal errors, ВО117: a file git does not see, ticked in the copy, went over the project's own
    file of that name (the row said «заменит файл проекта»), and the old one was gone for good - git does not keep
    it, «Изменения» has no record of such a write. Now the old bytes are kept first in the hub's data folder (never
    in the project, where a kept `.env` could be committed), and the answer and the window's line say where."""
    from app.ui.sandbox_view import applied_text

    folder, project = tmp_path / "worktrees", project_of(repo)
    inside = sb.ensure(folder, "conv-r", project).root
    (inside / "build").mkdir(exist_ok=True)
    (inside / "build" / "out.bin").write_bytes(b"new")  # the project has its own build/out.bin, \0\1\2
    write(inside, "fresh.md", "f\n")
    done = sb.apply(folder, "conv-r", project, only=["build/out.bin", "fresh.md"])
    assert (repo / "build" / "out.bin").read_bytes() == b"new"
    kept = done.get("replaced")  # the old code: no such field, the old bytes gone
    assert kept is not None and kept["files"] == ["build/out.bin"], done
    where = Path(kept["folder"])
    assert where.is_relative_to(tmp_path / "replaced") and not where.is_relative_to(repo)
    assert (where / "build" / "out.bin").read_bytes() == b"\0\1\2"
    assert kept["folder"] in applied_text(done)


def test_a_node_projects_copy_gets_its_packages_and_removing_the_copy_leaves_them(repo, tmp_path):
    """«Стабилизация», portion 6 (found at 61.4): a task's copy is a git worktree, and node_modules is never
    committed - a Node project's checks could not run there, and the hub did not offer them. Now the copy's
    node_modules is a link (a junction) to the project's own when git ignores it there, the project's scripts are
    offered, and they run in the copy with its packages - real git, real npm; removing the copy (git, then
    shutil.rmtree when git cannot) removes the link alone, the project's packages stay. A project whose git does not
    ignore node_modules gets no link: applying the copy would carry it into the project."""
    import shutil

    from hub import checks

    npm = shutil.which(checks.NPM)
    if npm is None:
        pytest.skip("npm is not on this computer")
    (repo / "package.json").write_text('{"scripts": {"lint": "node lint.js", "test": "node test.js"}}',
                                       encoding="utf-8", newline="\n")  # fmt: skip
    (repo / "lint.js").write_text("console.log('чисто')\n", encoding="utf-8", newline="\n")
    (repo / "test.js").write_text("if (require('tiny') !== 41) process.exit(1)\n", encoding="utf-8", newline="\n")
    with (repo / ".gitignore").open("a", encoding="utf-8", newline="\n") as ignored:
        ignored.write("node_modules/\n")
    run_git(repo, "add", "package.json", "lint.js", "test.js", ".gitignore")
    run_git(repo, "commit", "-q", "-m", "node")
    package = repo / "node_modules" / "tiny"
    package.mkdir(parents=True)
    (package / "index.js").write_text("module.exports = 41\n", encoding="utf-8", newline="\n")
    assert checks.found(repo) == [f"{checks.NPM} run lint", f"{checks.NPM} test"]  # the old code: none

    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-n", project)
    assert (inside.root / "node_modules" / "tiny" / "index.js").is_file()  # the old code: no node_modules
    ran = subprocess.run([npm, "test"], cwd=inside.root, capture_output=True, timeout=120)
    assert ran.returncode == 0, ran.stderr.decode("utf-8", "replace")
    assert sb.changes(folder, "conv-n", project)["files"] == []  # the link is no change of the copy
    sb.discard(folder, "conv-n", project)
    assert not inside.root.exists() and (package / "index.js").is_file()  # git went no further than the link

    again = sb.ensure(folder, "conv-m", project)
    git = subprocess.run(["git", "-C", str(repo), "worktree", "list"], capture_output=True, text=True).stdout
    assert str(again.root.name) in git.replace("\\", "/")
    shutil.rmtree(again.root)  # as discard does when git cannot remove it
    assert (package / "index.js").is_file()
    run_git(repo, "worktree", "prune")

    plain = tmp_path / "plain"
    shutil.copytree(repo, plain, ignore=shutil.ignore_patterns("node_modules", ".git"))
    (plain / ".gitignore").write_text("secret.txt\n", encoding="utf-8", newline="\n")
    run_git(plain, "init", "-q", "-b", "main")
    run_git(plain, "add", ".")
    run_git(plain, "commit", "-q", "-m", "first")
    (plain / "node_modules" / "tiny").mkdir(parents=True)
    assert checks.found(plain) == []  # git does not ignore its packages: not offered
    copy = sb.ensure(folder, "conv-p", project_of(plain, "p2"))
    assert not (copy.root / "node_modules").exists()
    sb.discard(folder, "conv-p", project_of(plain, "p2"))


@contextlib.contextmanager
def a_program(opening, cwd):
    """A real program that runs `opening` (Python: it opens a file) and stays at work in `cwd`. The interpreter
    itself, not the virtual environment's python.exe: that one starts the interpreter as its child, which lives on a
    moment after its starter is killed - with the file still open."""
    code = f"import time\n{opening}\nprint('up', flush=True)\ntime.sleep(120)\n"
    python = getattr(sys, "_base_executable", None) or sys.executable
    program = subprocess.Popen([python, "-c", code], cwd=cwd, stdout=subprocess.PIPE)
    try:
        assert program.stdout.readline().strip() == b"up"
        yield program
    finally:
        program.kill()
        program.wait()
        program.stdout.close()


HELD = pytest.mark.skipif(sys.platform != "win32", reason="Windows holds a file another program has open; a Mac lets "
                          "it be replaced and deleted")  # fmt: skip


def a_program_holding(file):
    """A real program at work in the file's folder with the file open, as a server the model started in the copy
    holds its log: Windows lets nobody delete or move that file, nor the folder around it."""
    return a_program(f"log = open({str(file)!r}, 'w')\nlog.write('up')\nlog.flush()", file.parent)


def a_program_reading(file, *, shared):
    """Another program has the project's file open: `shared` - others may read and write it meanwhile (an editor,
    Python's own open), but not replace or delete it; not shared - nobody else opens it at all."""
    if shared:
        return a_program(f"held = open({str(file)!r}, 'rb')", file.parent.parent)
    alone = ("import ctypes\nkernel = ctypes.WinDLL('kernel32', use_last_error=True)\n"
             "kernel.CreateFileW.restype = ctypes.c_void_p\n"
             "kernel.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p, "
             "ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]\n"
             f"held = kernel.CreateFileW({str(file)!r}, 0x80000000, 0, None, 3, 0, None)\n"  # GENERIC_READ, no sharing
             "assert held not in (None, ctypes.c_void_p(-1).value), ctypes.get_last_error()")  # fmt: skip
    return a_program(alone, file.parent.parent)


def worktrees(repo):
    return subprocess.run(["git", "-C", str(repo), "worktree", "list", "--porcelain"], capture_output=True,
                          text=True).stdout  # fmt: skip


@HELD
@pytest.mark.parametrize("ended_by", ["apply", "discard"])
def test_a_copy_a_program_still_works_in_is_made_anew(repo, tmp_path, ended_by):
    """The audit of internal errors, ВО35 (step 1.3): a server the model started in the copy holds a file there, the
    user presses «Применить» or «Отбросить» - the folder could not be removed, stayed without its `.git`, and every
    next write of the chat was refused for good: «fatal: '…' already exists». Now the copy is made anew around what
    is held, and goes whole once the program has ended."""
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-h", project)
    write(inside.root, "docs.md", "# doc\n")
    with a_program_holding(inside.root / "server.log"):
        if ended_by == "apply":
            assert sb.apply(folder, "conv-h", project)["applied"] == ["docs.md", "server.log"]
        else:
            sb.discard(folder, "conv-h", project)
        assert (inside.root / "server.log").exists() and not (inside.root / ".git").exists()  # held: it could not go
        again = sb.ensure(folder, "conv-h", project)  # the model's next write: the old code - «already exists»
        assert again.root == inside.root and (again.root / "src" / "app.py").read_text(encoding="utf-8") == (
            "print('hi')\n")  # fmt: skip
        write(again.root, "more.md", "ещё\n")
        found = sb.changes(folder, "conv-h", project)
        assert found["exists"] and {"path": "more.md", "status": "added"} in named(found)
        assert str(again.root).replace("\\", "/").lower() in worktrees(repo).lower()  # git knows where the copy is
        assert sb.ensure(folder, "conv-h", project).root == again.root  # and the next turn finds the same copy
    sb.discard(folder, "conv-h", project)  # the program has ended: all of it goes
    assert not inside.root.exists() and "sandbox" not in worktrees(repo) and refs(repo) == ""
    assert [p.name for p in inside.root.parent.iterdir()] == []  # nothing left beside it either


def test_a_folder_left_at_the_copys_place_is_moved_aside_and_swept(repo, tmp_path):
    """ВО35: a folder at the copy's place that is no copy - a turn wrote into it after its copy was thrown away -
    refused every `git worktree add`. It is moved aside (`<name>.gone-<stamp>`), the copy is made in its place, and
    the sweep of left sandboxes removes what was moved, the chat alive or not."""
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = sb.ensure(folder, "conv-g", project)
    sb.discard(folder, "conv-g", project)
    (inside.root / "src").mkdir(parents=True)
    write(inside.root, "src/new.py", "x = 1\n")  # the running turn's next write, after the discard under it
    again = sb.ensure(folder, "conv-g", project)  # the old code: «already exists»
    assert (again.root / "README.md").is_file() and not (again.root / "src" / "new.py").exists()
    (aside,) = [p for p in again.root.parent.iterdir() if p != again.root]
    assert aside.name.startswith("p1.gone-") and (aside / "src" / "new.py").read_text(encoding="utf-8") == "x = 1\n"
    assert sb.orphans(folder, {"conv-g"}, {project.id: project}) == []  # the chat is alive: its copy stays
    assert not aside.exists() and (again.root / ".git").exists()


def test_discarding_while_the_model_writes_waits_for_its_turn(hub, repo):  # noqa: F811
    """ВО35: «Отбросить» while the chat's turn ran removed the copy under it, the turn's next write put a folder back
    in its place, and the chat's sandbox was broken for good. Now it waits for the turn's end, as «Применить» does
    (19.7): `deferred`, then `sandbox.discarded` with `after_turn` - and the next turn works in a copy made anew."""

    def written(n, name):
        return {"id": f"w{n}", "name": "write_file", "input": {"project": "proj", "path": name, "content": "# Н\n"}}

    asks = {"id": "c1", "name": "run_command", "input": {"project": "proj", "command": "echo x"}}
    pid, conv, provider = setup_chat(hub, repo, [[written(1, "docs/a.md")], [asks], [written(2, "docs/b.md")]],
                                     mode="sandbox")  # fmt: skip
    copy = sb.place(hub.app.state.chat.sandboxes, conv, project_of(repo, pid))
    say(hub, conv)
    asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # the turn waits for the user: busy
    said = hub.post(f"/v1/conversations/{conv}/sandbox/{pid}/discard")
    under_the_turn = (copy / "docs" / "a.md").is_file()
    hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
    finished(hub, conv)
    provider.steps += [[written(3, "docs/c.md")]]
    say(hub, conv)
    result = [m["content"][0] for m in finished(hub, conv) if m["role"] == "tool"][-1]
    assert result["error"] is False, result["output"]  # the old code: «… could not be made (… already exists)»
    assert said.status_code == 200 and said.json() == {"discarded": None, "deferred": True} and under_the_turn
    assert (copy / ".git").exists() and (copy / "docs" / "c.md").is_file()
    assert not (copy / "docs" / "a.md").exists() and not (copy / "docs" / "b.md").exists()  # the turn's: thrown away
    events = hub.get("/v1/feed", params={"types": "sandbox.discarded"}).json()["events"]
    assert [e["payload"].get("after_turn") for e in events] == [True]
    assert hub.post(f"/v1/conversations/{conv}/sandbox/{pid}/discard").json() == {"discarded": pid}  # idle: at once
    assert not copy.exists()


THREE = ("a.txt", "b.txt", "c.txt")


def three_files(repo):
    """Three files committed in the project, as `three_changed` then changes all of them in a copy."""
    for name in THREE:
        write(repo, name, "old\n")
    run_git(repo, "add", *THREE)
    run_git(repo, "commit", "-q", "-m", "three files")


def three_changed(folder, chat, project):
    inside = sb.ensure(folder, chat, project)
    for name in THREE:
        write(inside.root, name, "new\n")
    return inside


@contextlib.contextmanager
def trouble_with(file, trouble):
    """The project's file cannot be replaced: read-only, or another program has it open."""
    if trouble == "read-only":
        file.chmod(stat.S_IREAD)
        try:
            yield
        finally:
            file.chmod(stat.S_IREAD | stat.S_IWRITE)  # Windows: the read-only mark off; a Mac: readable again too
    else:
        with a_program_reading(file, shared=trouble == "open in a program that lets others read it"):
            yield


TROUBLES = {
    "read-only": "файл b.txt только для чтения — ничего не перенесено",
    "open in a program that lets others read it": "файл b.txt занят другой программой — ничего не перенесено",
    "open in a program that shares it with nobody": "файл b.txt занят другой программой — ничего не перенесено",
}


@pytest.mark.parametrize("trouble", [t if t == "read-only" else pytest.param(t, marks=HELD) for t in TROUBLES])
def test_applying_is_all_or_nothing(repo, tmp_path, trouble):
    """The audit of internal errors, ВО36 (step 1.11): «Применить» wrote the files one after another, and one that
    could not be written - read-only, or open in another program - stopped it in the middle with an error that is no
    SandboxError (HTTP 500): `a.txt` new, `b.txt` and `c.txt` old. Now every file is looked at before the first
    write, and the refusal is in words: the project as it was, the copy whole, and the same «Применить» goes through
    once the file is free."""
    three_files(repo)
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = three_changed(folder, "conv-t", project)
    with trouble_with(repo / "b.txt", trouble), pytest.raises(sb.SandboxError) as refused:
        sb.apply(folder, "conv-t", project)
    assert str(refused.value) == TROUBLES[trouble]
    assert [(repo / name).read_text(encoding="utf-8") for name in THREE] == ["old\n"] * 3  # the old code: a.txt new
    assert (inside.root / ".git").exists() and [f["path"] for f in sb.changes(folder, "conv-t", project)["files"]] == [
        *THREE]  # fmt: skip
    assert [p.name for p in repo.iterdir() if p.name.endswith(".localchat")] == []  # nothing half-written beside them
    assert sb.apply(folder, "conv-t", project) == {"applied": [*THREE], "conflicts": [], "kept": []}
    assert [(repo / name).read_text(encoding="utf-8") for name in THREE] == ["new\n"] * 3


def test_a_write_that_fails_in_the_middle_puts_back_what_was_written(repo, tmp_path):
    """ВО36: what no look beforehand foresees - here a file of the person's own stands where the copy's new folder
    must go - stops the writing in the middle; what was written by then goes back: the changed file as it was, the
    new file and the folder made for it away."""
    three_files(repo)
    folder = tmp_path / "worktrees"
    project = project_of(repo)
    inside = three_changed(folder, "conv-m", project)
    (inside.root / "aa" / "deep").mkdir(parents=True)
    write(inside.root, "aa/deep/x.txt", "x\n")
    (inside.root / "docs").mkdir()
    write(inside.root, "docs/new.md", "# Н\n")
    write(repo, "docs", "the person's own file, not in git\n")  # a file where the copy has a folder
    with pytest.raises(sb.SandboxError) as refused:
        sb.apply(folder, "conv-m", project)
    assert str(refused.value).startswith("файл docs/new.md не записался: ")
    assert str(refused.value).endswith(" — ничего не перенесено")
    assert [(repo / name).read_text(encoding="utf-8") for name in THREE] == ["old\n"] * 3  # the old code: a.txt new
    assert not (repo / "aa").exists() and (repo / "docs").read_text(encoding="utf-8").startswith("the person's")
    assert (inside.root / "docs" / "new.md").is_file()  # the copy stays whole


def test_a_refused_apply_is_said_in_words_at_once_and_after_the_turn(hub, repo):  # noqa: F811
    """ВО36: the route answered 500 to a file that could not be written, and an apply that waited for the turn's end
    (19.7) failed with a line in the log alone. Now: 409 with the words, and `sandbox.apply_failed` with them."""
    three_files(repo)
    asks = {"id": "c1", "name": "run_command", "input": {"project": "proj", "command": "echo x"}}
    pid, conv, _provider = setup_chat(hub, repo, [[asks]], mode="sandbox")
    three_changed(hub.app.state.chat.sandboxes, conv, project_of(repo, pid))
    url = f"/v1/conversations/{conv}/sandbox/{pid}/apply"
    with trouble_with(repo / "b.txt", "read-only"):
        said = hub.post(url)
        assert (said.status_code, said.json()["detail"]) == (409, TROUBLES["read-only"])
        say(hub, conv)
        asked = wait(lambda: hub.get("/v1/approvals").json()["approvals"])[0]  # the turn waits for the user: busy
        assert hub.post(url).json()["deferred"] is True
        hub.post(f"/v1/approvals/{asked['id']}", json={"allow": False})
        finished(hub, conv)
    failed = [e["payload"] for e in hub.get("/v1/feed", params={"types": "sandbox.*"}).json()["events"]
              if e["type"] == "sandbox.apply_failed"]  # fmt: skip
    assert [(f["project_id"], f["detail"]) for f in failed] == [(pid, TROUBLES["read-only"])]
    assert [(repo / name).read_text(encoding="utf-8") for name in THREE] == ["old\n"] * 3
    assert hub.post(url).json()["applied"] == [*THREE]  # the file is free: it goes


# --- the audit of internal errors, part 1 (step 1.2): files git does not see are shown and go by a tick ---


def test_files_git_does_not_see_go_to_the_project_by_a_tick(repo, tmp_path, monkeypatch):
    """ВО34 (the user's word, question 1: «показывать и переносить по галочке»): what .gitignore hides - an .env the
    model wrote, what a build left in build/ - was in no list of the copy's changes, went nowhere on «Применить», and
    was removed with the copy; neither the model nor the window was told. Now the copy's changes name such files
    apart (`hidden`), a ticked one goes onto the project as the others do, and an apply that leaves them behind says
    how many stayed or went with the copy. Packages and caches are not such files: skipping them is meant."""
    folder, project = tmp_path / "worktrees", project_of(repo)
    write(repo, ".gitignore", "secret.txt\nbuild/\n.env\ndist/\nnode_modules/\n__pycache__/\n")
    run_git(repo, "add", ".gitignore")
    run_git(repo, "commit", "-q", "-m", "more is hidden")

    def copy(chat, files):
        inside = sb.ensure(folder, chat, project).root
        for name, text in files.items():
            (inside / name).parent.mkdir(parents=True, exist_ok=True)
            write(inside, name, text)
        return inside

    def hidden(chat):
        return [(h["path"], h["replaces"]) for h in sb.changes(folder, chat, project)["hidden"]]

    inside = copy("conv-h1", {"docs.md": "# Доки\n", ".env": "KEY=1\n", "build/result.txt": "built\n",
                              "node_modules/pkg/index.js": "x\n", "src/__pycache__/app.pyc": "x\n"})  # fmt: skip
    done = sb.apply(folder, "conv-h1", project, only=["docs.md", ".env", "build/result.txt"])
    assert done == {"applied": ["docs.md", ".env", "build/result.txt"], "conflicts": [], "kept": []}
    assert (repo / ".env").read_text(encoding="utf-8") == "KEY=1\n"
    assert (repo / "build" / "result.txt").read_text(encoding="utf-8") == "built\n"
    assert (repo / "build" / "out.bin").read_bytes() == b"\0\1\2"  # the project's own hidden files stay
    assert not (repo / "node_modules").exists() and not (repo / "src" / "__pycache__").exists()
    assert not inside.exists()

    # without its tick a hidden file stays behind - and the answer says how many went with the copy
    copy("conv-h2", {"more.md": "# Ещё\n", ".env": "KEY=2\n", "build/result.txt": "built\n", "build/new.txt": "n\n"})
    assert named(sb.changes(folder, "conv-h2", project)) == [{"path": "more.md", "status": "added"}]
    assert hidden("conv-h2") == [(".env", True), ("build/new.txt", False)]  # one the project has as it is: not shown
    done = sb.apply(folder, "conv-h2", project)
    assert done == {"applied": ["more.md"], "conflicts": [], "kept": [], "hidden_lost": 2}
    assert (repo / ".env").read_text(encoding="utf-8") == "KEY=1\n" and not (repo / "build" / "new.txt").exists()

    # a folder of many files is one row; what stays in a copy that stays is said too
    monkeypatch.setattr(sb, "HIDDEN_MAX", 3)
    many = {f"dist/f{n}.js": f"{n}\n" for n in range(4)}
    inside = copy("conv-h3", {"a.md": "a\n", "b.md": "b\n", **many, "dist/__pycache__/x.pyc": "x\n"})
    found = sb.changes(folder, "conv-h3", project)
    assert [(h["path"], h.get("folder", False), h["replaces"]) for h in found["hidden"]] == [("dist/", True, False)]
    done = sb.apply(folder, "conv-h3", project, only=["a.md"])
    assert done == {"applied": ["a.md"], "conflicts": [], "kept": ["b.md"], "hidden_left": 1}
    done = sb.apply(folder, "conv-h3", project, only=["dist/"])
    assert done == {"applied": sorted(many), "conflicts": [], "kept": ["b.md"]}
    assert sorted(p.name for p in (repo / "dist").iterdir()) == [f"f{n}.js" for n in range(4)]  # and no cache
    assert inside.exists() and sb.changes(folder, "conv-h3", project)["hidden"] == []  # the project has them all
    with pytest.raises(sb.SandboxError, match="not in the sandbox: nope"):
        sb.apply(folder, "conv-h3", project, only=["nope.txt"])


def test_a_sandbox_chat_says_what_git_does_not_see(hub, repo):  # noqa: F811
    """ВО34 through the hub: the write tool tells the model that git ignores the file it wrote - it is in no diff and
    reaches the project only by the user's tick; the window's list names it apart, and «Применить» with its tick
    takes it."""
    write(repo, ".gitignore", "secret.txt\nbuild/\n*.local\n")
    run_git(repo, "add", "-A")
    run_git(repo, "commit", "-q", "-m", "the user's own work, committed")
    local = {"id": "w1", "name": "write_file",
             "input": {"project": "proj", "path": "settings.local", "content": "port = 1\n"}}  # fmt: skip
    doc = {"id": "w2", "name": "write_file", "input": {"project": "proj", "path": "docs.md", "content": "# Д\n"}}
    pid, conv, _provider = setup_chat(hub, repo, [[local, doc]], mode="sandbox")
    say(hub, conv)
    results = {c["id"]: c for m in finished(hub, conv) if m["role"] == "tool" for c in m["content"]}
    assert "git ignores this file" in results["w1"]["output"] and "only if the user ticks it" in results["w1"]["output"]
    assert "git ignores" not in results["w2"]["output"] and "in the sandbox" in results["w2"]["output"]
    shown = hub.get(f"/v1/conversations/{conv}/sandbox").json()
    assert shown["goal"] is False and named(shown["projects"][0]) == [{"path": "docs.md", "status": "added"}]
    assert [(h["path"], h["status"], h["replaces"]) for h in shown["projects"][0]["hidden"]] == [
        ("settings.local", "hidden", False)]  # fmt: skip
    url = f"/v1/conversations/{conv}/sandbox/{pid}/apply"
    assert hub.post(url, json={"files": ["settings.local"]}).json() == {
        "applied": ["settings.local"], "conflicts": [], "kept": ["docs.md"]}  # fmt: skip
    assert (repo / "settings.local").read_text(encoding="utf-8") == "port = 1\n" and not (repo / "docs.md").exists()
    assert hub.get(f"/v1/conversations/{conv}/sandbox").json()["projects"][0]["hidden"] == []
    assert hub.post(url).json() == {"applied": ["docs.md"], "conflicts": [], "kept": []}
