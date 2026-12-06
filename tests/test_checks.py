"""A project's own checks (stage 61.4): found by its files, with their programs on this computer - real folders, and
PATH a folder of real (empty) program files, so `shutil.which` looks as it does on the user's computer."""

import os
import shlex

from hub import checks

WINDOWS = os.name == "nt"


def program(folder, stem):
    """A real (empty) program file: an .exe on Windows; on a Mac one without an extension that may be run."""
    path = folder / (f"{stem}.exe" if WINDOWS else stem)
    path.write_bytes(b"")
    path.chmod(0o755)
    return path


def called(path) -> str:
    """How the terminal's shell calls a program by its path: PowerShell's `&`, a Mac shell's quoted path (M1.6)."""
    return f'& "{path}"' if WINDOWS else shlex.quote(str(path))


def test_a_projects_checks_are_found_by_its_files(tmp_path, monkeypatch):
    on_path = tmp_path / "bin"
    on_path.mkdir()
    for name in ("cargo", "go"):
        program(on_path, name)
    monkeypatch.setenv("PATH", str(on_path))

    python = tmp_path / "my py"  # a space in the path: the shell is given it quoted
    scripts = python / ".venv" / ("Scripts" if WINDOWS else "bin")
    scripts.mkdir(parents=True)
    ruff, py = (program(scripts, name) for name in ("ruff", "python"))  # its own environment's; no mypy among them
    program(scripts, "pytest")
    (python / "pyproject.toml").write_text("[tool.ruff]\nline-length = 100\n\n[tool.mypy]\nstrict = true\n",
                                           encoding="utf-8")  # fmt: skip
    (python / "tests").mkdir()
    assert checks.found(python) == [f"{called(ruff)} check .", f"{called(py)} -m pytest -q"]
    (python / "tests").rmdir()
    assert checks.found(python) == [f"{called(ruff)} check ."]  # no tests: no pytest

    rust, go, node, bare = (tmp_path / n for n in ("rust", "go", "node", "bare"))
    for folder in (rust, go, node, bare):
        folder.mkdir()
    (rust / "Cargo.toml").write_text('[package]\nname = "x"\n', encoding="utf-8")
    (go / "go.mod").write_text("module x\n", encoding="utf-8")
    (node / "package.json").write_text('{"scripts": {"test": "jest"}}', encoding="utf-8")
    (bare / "pyproject.toml").write_text("[tool.ruff\nbroken", encoding="utf-8")  # not TOML: nothing, no failure
    (bare / "tests").mkdir()
    assert checks.found(rust) == ["cargo test"]
    assert checks.found(go) == ["go vet ./...", "go test ./..."]
    assert checks.found(node) == []  # its packages are not here: nothing to run its scripts with (portion 6)
    assert checks.found(bare) == []  # no environment of its own, no python or pytest on PATH
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    assert checks.found(rust) == [] and checks.found(go) == []  # their programs are not on this computer
