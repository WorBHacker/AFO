"""Projects (stage 2): the registry, staying inside the project, trees with .gitignore, files, git."""

import asyncio
import os
import threading
import time

import pytest
from starlette.testclient import TestClient

from app.hub_client import HubClient, HubError
from common.paths import data_paths
from hub import cards, projects
from hub.auth import create_client
from hub.db import Database, migrate
from hub.projects import ProjectError
from hub.server import create_app
from hub.settings import HubSettings
from tests.conftest import run_git

BASE = "http://127.0.0.1:8765"


@pytest.fixture
def db():
    database = Database(data_paths().ensure().db)
    database.call(migrate)
    yield database
    database.close()


# --- the registry ---


def test_registry(db, repo, tmp_path):
    project = db.call(lambda c: projects.add_project(c, str(repo / "src" / "..")))
    assert project.path == str(repo.resolve()) and project.name == "proj" and project.cloud_ok is False
    with pytest.raises(ProjectError, match="already"):
        db.call(lambda c: projects.add_project(c, str(repo).upper()))  # Windows paths ignore case
    with pytest.raises(ProjectError, match="no such folder"):
        db.call(lambda c: projects.add_project(c, str(tmp_path / "missing")))
    with pytest.raises(ProjectError, match="not a folder"):
        db.call(lambda c: projects.add_project(c, str(repo / "README.md")))
    with pytest.raises(ProjectError, match="whole drive"):
        db.call(lambda c: projects.add_project(c, repo.anchor))
    changed = db.call(lambda c: projects.update_project(c, project.id, name="Мой", cloud_ok=True))
    assert (changed.name, changed.cloud_ok) == ("Мой", True)
    assert [p.id for p in db.call(projects.list_projects)] == [project.id]
    assert db.call(lambda c: projects.remove_project(c, project.id))
    assert repo.is_dir()  # forgetting a project never touches its folder


def test_paths_stay_inside_the_project(repo):
    root = repo.resolve()
    assert projects.resolve_inside(root, "src/app.py") == root / "src" / "app.py"
    assert projects.resolve_inside(root, "\\src\\app.py") == root / "src" / "app.py"
    # a full path into the project is that file - on a Mac it was taken from the project's root, a folder of the
    # path's names made inside it (the macOS plan, M1.4б: a goal's «не трогать» did not hold it)
    assert projects.resolve_inside(root, str(root / "src" / "app.py")) == root / "src" / "app.py"
    # "C:" alone would be the current folder of the project's own drive - inside; another drive is not; a Mac's path
    # from its root is a full one
    escapes = ["../outside.txt", "src/../../outside.txt", str(root.parent / "outside.txt")]
    escapes += ["Z:/elsewhere"] if os.name == "nt" else ["/src/app.py"]
    for escape in escapes:
        with pytest.raises(ProjectError, match="leaves the project"):
            projects.resolve_inside(root, escape)


# --- trees and files ---


def test_tree_follows_gitignore(repo):
    root = repo.resolve()
    top = projects.tree(root)
    assert [(e["name"], e["dir"]) for e in top] == [
        ("src", True),
        (".gitignore", False),
        ("notes.txt", False),  # untracked but not ignored: shown
        ("README.md", False),
    ]
    assert [e["path"] for e in projects.tree(root, "src")] == ["src/app.py"]
    with pytest.raises(ProjectError):
        projects.tree(root, "README.md")


def test_a_git_tree_hides_caches_git_does_not_keep(repo):
    """31.4 (live, 2026-11-08): a git project with no .gitignore showed `__pycache__` and `.pytest_cache` in its tree,
    and coder's card draft described them. A cache folder git keeps nothing of is left out there too; one whose
    files git tracks (a committed `.idea/`) stays."""
    root = repo.resolve()
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "app.cpython-314.pyc").write_bytes(b"\0pyc")
    (root / "src" / "__pycache__").mkdir()
    (root / "src" / "__pycache__" / "app.cpython-314.pyc").write_bytes(b"\0pyc")
    (root / ".pytest_cache" / "v").mkdir(parents=True)
    (root / ".pytest_cache" / "v" / "nodeids").write_text("[]", encoding="utf-8")
    (root / ".idea").mkdir()
    (root / ".idea" / "project.xml").write_text("<project/>\n", encoding="utf-8")
    run_git(root, "add", ".idea/project.xml")
    run_git(root, "commit", "-q", "-m", "ide settings")
    assert [e["name"] for e in projects.tree(root) if e["dir"]] == [".idea", "src"]
    assert [e["path"] for e in projects.tree(root, "src")] == ["src/app.py"]
    assert "__pycache__/" not in "\n".join(cards._tree(root))


def test_tree_without_git_hides_noise(tmp_path):
    root = tmp_path / "plain"
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / ".venv").mkdir()
    (root / "main.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
    assert [e["name"] for e in projects.tree(root.resolve())] == ["main.py"]


def test_secret_files_are_marked_in_the_tree(repo):
    (repo / "deploy.pem").write_text("-----BEGIN PRIVATE KEY-----", encoding="utf-8")
    (repo / ".env.example").write_text("API_KEY=", encoding="utf-8")
    marks = {e["name"]: e["secret"] for e in projects.tree(repo.resolve())}
    assert marks["deploy.pem"] is True and marks[".env.example"] is False and marks["README.md"] is False


def test_reading_files(repo):
    root = repo.resolve()
    readme = projects.read_file(root, "README.md")
    assert readme["text"] == "# Проект\n" and readme["encoding"] == "utf-8" and not readme["binary"]
    (repo / "old.txt").write_bytes("привет".encode("cp1251"))
    assert projects.read_file(root, "old.txt")["text"] == "привет"
    assert projects.read_file(root, "build/out.bin")["binary"] is True
    big = projects.read_file(root, "src/app.py", max_bytes=5)
    assert big["truncated"] is True and big["text"] == "print"
    with pytest.raises(ProjectError):
        projects.read_file(root, "src")


# --- git ---


def test_git_status_log_and_diff(repo, tmp_path):
    root = repo.resolve()
    status = projects.git_status(root)
    assert status["repo"] and status["branch"] == "main"
    assert {(c["path"], c["index"] + c["worktree"]) for c in status["changes"]} == {
        ("src/app.py", " M"),
        ("notes.txt", "??"),
    }
    (log,) = projects.git_log(root)
    assert log["subject"] == "first" and log["author"] == "Test"
    diff = projects.git_diff(root, "src/app.py")["diff"]
    assert "+print('new line')" in diff
    assert "+свежий файл" in projects.git_diff(root, "notes.txt")["diff"]  # untracked: all new
    assert projects.git_diff(root, "src/app.py", staged=True)["diff"] == ""
    plain = tmp_path / "plain"
    plain.mkdir()
    assert projects.git_status(plain.resolve())["repo"] is False
    assert projects.git_log(plain.resolve()) == []


def test_a_git_whose_hook_does_not_end_is_left_in_its_time(repo):
    """The small leftovers, Х2 (P2): a git whose hook (here core.fsmonitor) does not end answered GitSilent only when
    the hook ended - subprocess.run killed git at the deadline and then waited for its pipes, which the hook still
    held: a hook that never ends held a worker of the hub for ever. Now git and what it started end at the deadline.
    Real git, a real hook."""
    run_git(repo, "config", "core.fsmonitor", "sleep 8 #")
    started = time.monotonic()
    with pytest.raises(projects.GitSilent):
        projects.git(repo, "status", timeout=1.0)
    assert time.monotonic() - started < 4.0  # the old code: the hook's 8 s
    run_git(repo, "config", "--unset", "core.fsmonitor")
    assert projects.git(repo, "status", timeout=10.0).returncode == 0


# --- the API ---


@pytest.fixture
def api():
    app = create_app(HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0))
    with TestClient(app, base_url=BASE) as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        yield client


def test_projects_api(api, repo):
    added = api.post("/v1/projects", json={"path": str(repo)})
    assert added.status_code == 201
    pid = added.json()["id"]
    assert added.json()["exists"] is True
    assert api.post("/v1/projects", json={"path": str(repo)}).status_code == 422
    assert [p["id"] for p in api.get("/v1/projects").json()["projects"]] == [pid]
    assert next(e["name"] for e in api.get(f"/v1/projects/{pid}/tree").json()["entries"]) == "src"
    assert api.get(f"/v1/projects/{pid}/file", params={"path": "README.md"}).json()["text"] == "# Проект\n"
    assert api.get(f"/v1/projects/{pid}/file", params={"path": "../x"}).status_code == 400
    git = api.get(f"/v1/projects/{pid}/git").json()
    assert git["branch"] == "main" and git["log"][0]["subject"] == "first"
    assert "+print('new line')" in api.get(f"/v1/projects/{pid}/diff", params={"path": "src/app.py"}).json()["diff"]
    assert api.patch(f"/v1/projects/{pid}", json={"name": "Хаб"}).json()["name"] == "Хаб"
    assert api.get("/v1/projects/nope/tree").status_code == 404


def test_only_the_app_changes_the_list(api, repo):
    cline = api.app.state.db.call(lambda c: create_client(c, "cline"))
    other = {"Authorization": f"Bearer {cline}"}
    assert api.post("/v1/projects", json={"path": str(repo)}, headers=other).status_code == 403
    pid = api.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    # reading is open as MCP has it (D32, D46): a cloud client does not see a local-only project, a local one does
    assert api.get(f"/v1/projects/{pid}/tree", headers=other).status_code == 404
    local = api.app.state.db.call(lambda c: create_client(c, "local-agent", cloud=False))
    assert api.get(f"/v1/projects/{pid}/tree", headers={"Authorization": f"Bearer {local}"}).status_code == 200
    assert api.delete(f"/v1/projects/{pid}", headers=other).status_code == 403
    assert api.delete(f"/v1/projects/{pid}").status_code == 204
    assert api.delete(f"/v1/projects/{pid}").status_code == 404
    (removed,) = api.get("/v1/feed", params={"types": "project.removed"}).json()["events"]
    assert removed["payload"] == {"id": pid, "name": "proj"}  # the log keeps what it was called


def test_the_hubs_data_folder_is_not_added_as_a_project(api, isolated_data_dir, tmp_path):
    """The «Проекты» audit (2026-11-30), finding 7: the hub's data folder, or a folder in it, could be added as a
    project - and for such a root nothing is «the hub's own» (so it is meant for the proving ground's copies, which
    live there): a model read the log and listed `tokens/app.token` and `hub.db`. Now the window's request and a
    settings file are refused in words; the folder that holds the data folder is a project as before, with the data
    closed; the hub's own copies go in by their own way."""
    data = isolated_data_dir
    for folder in (data, data / "logs", data / "tokens"):
        refused = api.post("/v1/projects", json={"path": str(folder)})  # the old code: 201, and its files were read
        assert refused.status_code == 422 and "папка данных AFO" in refused.json()["detail"], refused.text
    assert api.get("/v1/projects").json()["projects"] == []
    around = api.post("/v1/projects", json={"path": str(tmp_path)})  # the checkout that holds `data`: as it was
    assert around.status_code == 201
    pid = around.json()["id"]
    assert "data" not in [e["name"] for e in api.get(f"/v1/projects/{pid}/tree").json()["entries"]]
    assert api.get(f"/v1/projects/{pid}/file", params={"path": "data/logs/hub.log"}).status_code == 400
    copy = data / "proving" / "run-1"
    copy.mkdir(parents=True)
    with pytest.raises(ProjectError):
        api.app.state.db.call(lambda conn: projects.add_project(conn, str(copy)))
    own = api.app.state.db.call(lambda conn: projects.add_project(conn, str(copy), own=True))
    assert own.path == str(copy.resolve())


def test_a_deep_listing_asks_git_once(api, repo, monkeypatch):
    """The «Проекты» audit (2026-11-30), finding 10: `list_files` in depth asked git anew for every folder - whether
    it is a repository, then all its files: 12 × 8 folders at depth 3 took 3.9 s (108 listings). The window paid the
    same for each open folder when it read the tree again. Now one listing of several folders asks git once: the
    model's tool, and the window's GET …/trees for all its open folders. Real git, counted as it is asked."""
    from hub.tools import ToolContext, run_tool

    for a, b in [(a, b) for a in range(4) for b in range(3)]:
        (repo / f"pkg{a}" / f"sub{b}").mkdir(parents=True)
        (repo / f"pkg{a}" / f"sub{b}" / "m.py").write_bytes(b"x = 1\n")
    asked = []
    git = projects.git
    monkeypatch.setattr(projects, "git", lambda root, *args, **kw: (asked.append(args[0]), git(root, *args, **kw))[1])
    root = repo.resolve()
    project = projects.Project(id="p1", name="proj", path=str(root), description="", cloud_ok=False, created_at="",
                               updated_at="")  # fmt: skip
    listing, error = asyncio.run(run_tool("list_files", {"project": "proj", "depth": 3}, ToolContext([project])))
    lines = listing.splitlines()
    assert not error and lines[0] == "proj/" and lines[1:4] == ["pkg0/", "  sub0/", "    m.py  6 B"], listing
    assert sum(line.endswith("m.py  6 B") for line in lines) == 12 and "build/" not in lines  # git hides `build`
    assert asked.count("ls-files") == 1 and asked.count("rev-parse") == 1, asked  # the old code: 18 of each

    pid = api.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    one = {path: api.get(f"/v1/projects/{pid}/tree", params={"path": path}).json()["entries"]
           for path in ("", "src", "pkg0", "pkg0/sub1")}  # fmt: skip
    asked.clear()
    several = api.get(f"/v1/projects/{pid}/trees", params={"path": ["", "src", "pkg0", "pkg0/sub1", "gone"]})
    assert several.status_code == 200 and several.json()["folders"] == one  # a folder gone meanwhile is left out
    assert asked.count("ls-files") == 1, asked
    assert api.get(f"/v1/projects/{pid}/trees", params={"path": ["../.."]}).json()["folders"] == {}
    window = HubClient(BASE, api.headers["Authorization"].removeprefix("Bearer "), http=api)  # the window's own client
    assert window.trees(pid, ["", "pkg0/sub1", "gone"]) == {"": one[""], "pkg0/sub1": one["pkg0/sub1"]}
    with pytest.raises(HubError) as missing:
        window.trees("nope", [""])
    assert missing.value.status == 404
    cline = api.app.state.db.call(lambda c: create_client(c, "cline"))
    refused = api.get(f"/v1/projects/{pid}/trees", params={"path": [""]}, headers={"Authorization": f"Bearer {cline}"})
    assert refused.status_code == 403  # the window's own


def test_a_models_search_and_diff_leave_the_hub_free(api, tmp_path):
    """Audit #11: what a model may see of a search or a diff - each file asked whether it is a secret one, by its
    real file and its other names - was asked in the hub's event loop: thousands of files held every other request
    (and the window's events) up. Now it is asked aside; a secret file is still left out."""
    root, links = tmp_path / "big", tmp_path / "links"
    (root / "src").mkdir(parents=True)
    links.mkdir()
    files = [root / "src" / f"f{i}.txt" for i in range(2400)]
    for i, f in enumerate(files):
        f.write_bytes(b"one\n")
        os.link(f, links / f"f{i}.txt")  # another name: its names are listed to tell whether it is a secret
    (root / ".env").write_bytes(b"one\n")
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    for f in [*files, root / ".env"]:
        f.write_bytes(b"one\ntwo\n")
    pid = api.post("/v1/projects", json={"path": str(root)}).json()["id"]
    model = {"Authorization": "Bearer " + api.app.state.db.call(lambda c: create_client(c, "agent", cloud=False))}

    def longest_pause(ask):
        gaps, done = [], threading.Event()

        async def beat():
            last = time.perf_counter()
            while not done.is_set():
                await asyncio.sleep(0.005)
                now = time.perf_counter()
                gaps.append(now - last)
                last = now

        beating = api.portal.start_task_soon(beat)
        time.sleep(0.05)
        try:
            answer = ask()
        finally:
            done.set()
            beating.result(timeout=5)
        assert answer.status_code == 200, answer.text
        return answer.json(), max(gaps)

    searched, in_search = longest_pause(lambda: api.get(f"/v1/projects/{pid}/search", headers=model,
                                                        params={"q": "two", "limit": 5000}))  # fmt: skip
    diffed, in_diff = longest_pause(lambda: api.get(f"/v1/projects/{pid}/diff", headers=model))
    if os.name == "nt":
        assert len(searched["files"]) == len(files) and ".env" not in {f["path"] for f in searched["files"]}
        assert diffed["diff"].count("+two") > 1000 and "a/.env" not in diffed["diff"]
    else:  # a Mac lists no file's other names: one that has several is left out, as a secret's might be (M1.7)
        assert searched["files"] == [] and "+two" not in diffed["diff"]
    assert max(in_search, in_diff) < 0.5, f"the hub stood still: {in_search:.2f} s, {in_diff:.2f} s"  # it was 3.4 s
