"""Searching a project (stage 2, D26): ripgrep and the walk without it give the same answers."""

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import search
from hub.projects import ProjectError
from hub.server import create_app
from hub.settings import HubSettings

# whether ripgrep is here is asked in the test, inside its own AFO folder: asked as the tests were gathered it found
# the person's AFO's copy, and the test then ran without it - in a worktree, with no tools/ripgrep (2026-11-28)
ENGINES = [pytest.param(True, id="ripgrep"), pytest.param(False, id="walk")]


def found(result):
    return {f["path"]: [(m["line"], m["text"], m["ranges"]) for m in f["matches"]] for f in result["files"]}


@pytest.fixture
def tree(repo):
    (repo / "node_modules" / "lib").mkdir(parents=True)
    (repo / "node_modules" / "lib" / "x.js").write_text("print('in a cache')\n", encoding="utf-8")
    (repo / "long.txt").write_text("x" * 500 + " needle " + "y" * 500 + "\n", encoding="utf-8")
    return repo.resolve()


@pytest.mark.parametrize("use_ripgrep", ENGINES)
def test_search(tree, use_ripgrep):
    if use_ripgrep and search.ripgrep() is None:
        pytest.skip("no ripgrep: neither the checkout's tools/ripgrep, nor AFO's own, nor on PATH")

    def run(text, **kw):
        return search.search(tree, text, use_ripgrep=use_ripgrep, **kw)

    result = run("print")
    assert result["engine"] == ("ripgrep" if use_ripgrep else "walk")
    assert found(result) == {"src/app.py": [(1, "print('hi')", [[0, 5]]), (2, "print('new line')", [[0, 5]])]}
    assert result["matches"] == 2 and not result["truncated"]  # not in node_modules, not in what git ignores
    assert run("token")["files"] == []  # secret.txt is ignored by git
    assert found(run("файл")) == {"notes.txt": [(1, "свежий файл", [[7, 11]])]}  # characters, not bytes

    assert run("Print")["files"] == []  # smart case: a capital asks for exact case
    assert len(found(run("Print", case="insensitive"))["src/app.py"]) == 2
    assert [m[0] for m in found(run(r"print\('n.*'\)", regex=True))["src/app.py"]] == [2]
    assert found(run("Проект", glob="*.md")) == {"README.md": [(1, "# Проект", [[2, 8]])]}
    assert run("print", limit=1)["truncated"] is True

    (line,) = found(run("needle"))["long.txt"]
    text, ranges = line[1], line[2]
    assert len(text) <= search.MAX_LINE + 2 and text.startswith("…") and text.endswith("…")
    assert text[ranges[0][0] : ranges[0][1]] == "needle"  # the cut line still points at the match

    with pytest.raises(ProjectError):
        run("(", regex=True)
    with pytest.raises(ProjectError):
        run("   ")


@pytest.mark.parametrize("use_ripgrep", ENGINES)
def test_names_that_begin_with_a_dot_are_searched(tree, use_ripgrep):
    """The «Проекты» audit (2026-11-30), finding 5: ripgrep ran without `--hidden` and skipped every file and folder
    whose name begins with a dot (`.github`, `.gitlab-ci.yml`, `.eslintrc.json`) - the tree, find_files and the walk
    without ripgrep saw them, and a model asked about CI read «no matches». Both engines find them now; git's own
    folder stays out, as before."""
    if use_ripgrep and search.ripgrep() is None:
        pytest.skip("no ripgrep: neither the checkout's tools/ripgrep, nor AFO's own, nor on PATH")
    (tree / ".github" / "workflows").mkdir(parents=True)
    (tree / ".github" / "workflows" / "ci.yml").write_text("steps:\n  - run: lintword\n", encoding="utf-8")
    (tree / ".eslintrc.json").write_text('{"rules": "lintword"}\n', encoding="utf-8")
    (tree / "src" / "lint.py").write_text("lintword = 1\n", encoding="utf-8")
    result = search.search(tree, "lintword", use_ripgrep=use_ripgrep)
    assert result["engine"] == ("ripgrep" if use_ripgrep else "walk")
    assert sorted(found(result)) == [".eslintrc.json", ".github/workflows/ci.yml", "src/lint.py"]  # old ripgrep: one
    assert search.search(tree, "refs/heads/main", use_ripgrep=use_ripgrep)["files"] == []  # .git/HEAD is git's own


@pytest.mark.parametrize("use_ripgrep", ENGINES)
def test_a_file_in_neither_utf8_nor_cp1251_is_searched_as_it_is_shown(tree, use_ripgrep):
    """The «Проекты» audit (2026-11-30), finding 9: the walk without ripgrep tried UTF-8, then cp1251, and had no
    branch for «neither» (a byte 0x98): such a file first was an UnboundLocalError out of the search, after another
    file it was given that file's lines. Now it is read as the viewer reads it (`projects.decoded`): what cannot be
    read becomes «�», and a UTF-16 file with its mark is text too - as ripgrep takes both."""
    if use_ripgrep and search.ripgrep() is None:
        pytest.skip("no ripgrep: neither the checkout's tools/ripgrep, nor AFO's own, nor on PATH")
    (tree / "a_odd.txt").write_bytes(b"caf\x98 oddword\n")  # the first file of the walk
    (tree / "src" / "odd.txt").write_bytes(b"plain line\nna\x98ve oddword\n")  # after src/app.py
    (tree / "wide.txt").write_bytes("﻿первая\nвторая oddword\n".encode("utf-16-le"))
    result = found(search.search(tree, "oddword", use_ripgrep=use_ripgrep))
    assert result == {
        "a_odd.txt": [(1, "caf� oddword", [[5, 12]])],
        "src/odd.txt": [(2, "na�ve oddword", [[6, 13]])],
        "wide.txt": [(2, "вторая oddword", [[7, 14]])],
    }
    hits = found(search.search(tree, "print", use_ripgrep=use_ripgrep))  # nobody is given another file's lines
    assert hits == {"src/app.py": [(1, "print('hi')", [[0, 5]]), (2, "print('new line')", [[0, 5]])]}


def test_search_api(tree):
    app = create_app(
        HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0)
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        pid = client.post("/v1/projects", json={"path": str(tree)}).json()["id"]
        result = client.get(f"/v1/projects/{pid}/search", params={"q": "print"}).json()
        assert result["matches"] == 2 and result["files"][0]["path"] == "src/app.py"
        assert client.get(f"/v1/projects/{pid}/search", params={"q": "(", "regex": "true"}).status_code == 400
        assert client.get(f"/v1/projects/{pid}/search", params={"q": "x", "case": "loud"}).status_code == 400
