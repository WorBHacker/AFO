"""The goal's guard (stage 11.4, D44; the user's plan 6 and its idea 3): a failure's fingerprint without its noise,
the three signals of going round in circles, and the constraints the hub can check itself at a tool's call."""

import ctypes
import os
import sys
import unicodedata
from pathlib import Path

import pytest

from common import samepath
from hub import guard

TAIL = ("FAILED tests/test_x.py::test_y - AssertionError: 2 != 3\n1 failed in 0.53s\n12:01:33 "
        "C:\\Users\\U\\AppData\\Local\\Temp\\pytest-17\\x at 0x7ffde01a2b30")  # fmt: skip


def failed(tail, n=1):
    return [{"kind": "command", "n": n, "met": False, "tail": tail, "why": "ended with exit code 1 (expected 0)"}]


def test_a_failure_has_a_fingerprint_without_its_noise():
    again = TAIL.replace("0.53s", "1.20s").replace("12:01:33", "12:05:02").replace("pytest-17", "pytest-18")
    again = again.replace("0x7ffde01a2b30", "0x1234abcd")
    first = guard.fingerprint(failed(TAIL), [])
    assert first == guard.fingerprint(failed(again), []) and len(first) == 16  # the same failure, another moment
    assert first != guard.fingerprint(failed(TAIL.replace("test_y", "test_z")), [])  # another test
    assert first != guard.fingerprint(failed(TAIL.replace("2 != 3", "2 != 4")), [])  # another value
    assert guard.fingerprint([{"kind": "command", "n": 1, "met": True}], []) is None  # nothing failed
    broken = guard.fingerprint([], ["proj/a.py, line 3: does not parse (invalid syntax)"])
    assert broken and broken != first  # a file that does not parse is a failure too
    assert guard.failing(failed(TAIL) + failed("x", 2), ["proj/a.py, line 3: does not parse"]) == 3


def check(fp, route="continue", failing=1, at=""):
    return {"route": route, "fingerprint": fp, "failing": failing, "created_at": at}


def test_the_three_signals():
    assert guard.signal([], "a", 1, 0) is None
    assert guard.signal([check("a")], "a", 1, 0)[0] == "investigate"  # twice in a row: look for the cause first
    assert guard.signal([check("a"), check("b")], "a", 1, 0) is None
    seen = [check("a"), check("a", "investigate"), check(None, "investigated")]
    action, why = guard.signal(seen, "a", 1, 0)
    assert action == "blocked" and "3" in why  # the third time, after a look for the cause: the human
    assert guard.signal(seen, "b", 1, 0) is None  # another failure: it moved
    assert guard.signal([check("a"), check("b"), check("a")], "b", 1, 0)[0] == "investigate"  # a↔b
    swinging = [check("a"), check("b"), check("a", "investigate"), check(None, "investigated"), check("b"),
                check("a")]  # fmt: skip
    assert guard.signal(swinging, "b", 1, 0)[0] == "blocked"  # a↔b again after the look
    turns = guard.THRASH_TURNS
    assert guard.signal([check("a")], "b", 1, turns)[0] == "investigate"  # one file changed turn after turn
    assert guard.signal([check("a")], "b", 1, turns - 1) is None
    assert guard.signal([check("a")], "b", 0, turns) is None  # nothing fails: no thrashing
    # after the look too it only asks for the cause: which file was looked into is thrashing()'s to say (ВО7)
    assert guard.signal([check(None, "investigated")], "b", 1, turns)[0] == "investigate"
    assert guard.signal([check(None)], None, 0, 9) is None


def test_after_a_stop_or_a_stage_done_the_signals_count_afresh():
    """19.1: a stage accepted is progress, though the criteria fail the same way until the last stage."""
    assert guard.afresh(check("a", "paused")) and guard.afresh(check(None, "rolled_back"))
    assert not guard.afresh(check("a")) and not guard.afresh(check("a", "investigate"))
    done = {**check("a"), "results": [{"kind": "stage", "n": 1, "accepted": True, "why": ""}]}
    refused = {**check("a"), "results": [{"kind": "stage", "n": 1, "accepted": False, "why": "a.py does not parse"}]}
    assert guard.afresh(done) and not guard.afresh(refused)


def test_the_turns_that_changed_one_file_since_progress_was_last_made():
    """21.1: each check keeps what its turn changed; the count runs from where what fails last got fewer."""

    def turned(failing, *files):
        return {**check("x", failing=failing), "results": [{"kind": "turn", "files": list(files)}]}

    history = [turned(3, "a.py", "b.py"), turned(2, "a.py"), turned(2, "a.py", "c.py")]
    assert guard.thrashing(history, 2, ["a.py"]) == ("a.py", 2)  # 3 → 2 at the second: that turn made progress
    assert guard.thrashing(history, 1, ["a.py"]) == ("", 0)  # better now: nothing to count
    assert guard.thrashing([turned(2, "a.py")], 2, ["a.py", "a.py"]) == ("a.py", 2)  # never better: from the start
    assert guard.thrashing([check("x", failing=2)], 2, []) == ("", 0)  # a check with no turn kept (an old one)
    assert guard.turn_files(turned(1, "a.py")) == ["a.py"] and guard.turn_files(check("x")) == []


def test_the_constraints_the_hub_can_check():
    said = ["Не трогать: migrations/, *.lock", "только: src/, tests/", "не запускать: git push, npm publish",
            "Пиши понятно", "Don't touch: `build/`", "never run: rm"]  # fmt: skip
    rules = guard.rules(said)
    assert [(r.kind, r.text) for r in rules] == [
        ("paths_no", said[0]), ("paths_only", said[1]), ("commands_no", said[2]), ("paths_no", said[4]),
        ("commands_no", said[5])]  # fmt: skip
    assert [guard.checkable(s) for s in said] == [True, True, True, False, True, True]
    assert "«Не трогать: migrations/, *.lock»" in guard.refusal(rules, "write", "migrations/0001_init.py")
    assert guard.refusal(rules, "write", "src/poetry.lock") is not None  # a pattern matches the name anywhere
    assert guard.refusal(rules, "write", "src/app.py") is None and guard.refusal(rules, "write", "tests/a.py") is None
    assert "«только: src/, tests/»" in guard.refusal(rules, "write", "README.md")
    assert guard.refusal(rules, "write", "src/build/x.py") is None
    assert guard.refusal(rules, "write", "build/x") is not None
    assert guard.refusal(rules, "command", "git status") is None
    assert "«не запускать: git push, npm publish»" in guard.refusal(rules, "command", "cd sub && git push origin main")
    assert guard.refusal(rules, "command", "rm -r out") is not None
    assert guard.refusal(rules, "command", "rmdir x") is None
    assert guard.refusal(guard.rules(["Пиши понятно"]), "write", "anything.py") is None


def test_claude_codes_calls_as_the_guard_sees_them(tmp_path):
    """11.7: Claude Code asks for its edits and commands through the hub's permission tool - a goal's guard reads
    them there: a write with the path inside the project, a command with its text; the rest is not its business."""
    root = tmp_path / "proj"
    assert guard.claude_call("Edit", {"file_path": str(root / "src" / "a.py")}, root) == ("write", "src/a.py")
    assert guard.claude_call("Write", {"file_path": "notes.txt"}, root) == ("write", "notes.txt")
    assert guard.claude_call("NotebookEdit", {"notebook_path": str(root / "n.ipynb")}, root) == ("write", "n.ipynb")
    outside = guard.claude_call("Edit", {"file_path": str(tmp_path / "other.txt")}, root)
    assert outside[0] == "write" and outside[1].endswith("other.txt")  # «только: …» refuses it
    assert guard.claude_call("Bash", {"command": "git push"}, root) == ("command", "git push")
    assert guard.claude_call("PowerShell", {"command": "rm x"}, None) == ("command", "rm x")
    assert guard.claude_call("Read", {"file_path": "a.py"}, root) is None
    assert guard.claude_call("WebFetch", {"url": "https://example.com"}, root) is None


@pytest.mark.skipif(os.name != "nt", reason="Windows' names: a junction, 8.3, streams")
def test_dont_touch_holds_however_the_path_is_spelled(tmp_path):
    """ВО12: a constraint is matched with the file a write touches, not with the letters of its path - through
    `..`, a full path, another case, a backslash, a junction, a name Windows opens as another (a dot or a space at
    its end, a stream's name, a short name); Claude Code's writes are read the same way."""
    import _winapi

    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "migrations").mkdir()
    (root / "yarn.lock").write_bytes(b"{}\n")
    _winapi.CreateJunction(str(root / "migrations"), str(root / "src" / "way"))
    rules = guard.rules(["не трогать: migrations/, *.lock"])
    short = _short(root / "migrations")
    full = str(root / "migrations" / "0.sql")
    spelled = ["src/../migrations/0.sql", full, full.upper(), "migrations\\0.sql", "MIGRATIONS/0.sql",
               "migrations./0.sql", "src/way/0.sql", "new.lock.", "new.lock ", "new.lock. .", "yarn.lock::$DATA",
               "Yarn.LOCK", "src\\..\\yarn.lock", "src/new.lock.", *([f"{short}/0.sql"] if short else [])]  # fmt: skip
    for path in spelled:
        what, seen = guard.claude_call("Write", {"file_path": path}, root)
        assert guard.refusal(rules, what, seen) is not None, (path, seen)
    assert "forbids writing migrations/0.sql" in guard.refusal(rules, "write", "MIGRATIONS./0.sql ")
    assert "forbids writing new.lock" in guard.refusal(rules, "write", "new.lock::$DATA")
    for fine in ("src/app.py", "src/migrations.py", "migrations.txt", "lock.txt", "src/.../a.py"):
        assert guard.refusal(rules, *guard.claude_call("Write", {"file_path": fine}, root)) is None, fine
    only = guard.rules(["только: src/"])
    for path in ("src/../README.md", "src/../migrations/0.sql", str(root / "README.md"), "src./../README.md"):
        assert guard.refusal(only, *guard.claude_call("Edit", {"file_path": path}, root)) is not None, path
    assert guard.refusal(only, *guard.claude_call("Edit", {"file_path": "migrations/../src/a.py"}, root)) is None


@pytest.mark.skipif(sys.platform != "darwin", reason="a Mac's disk")
def test_dont_touch_holds_however_a_macs_path_is_spelled(tmp_path):
    """M1.4б: on a Mac as on Windows - through `..`, a link, a full path, another case (the disk takes names without
    case as it comes), and a name in NFD (how a Mac's Finder and keyboard may write «é») for a rule's NFC."""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "migrations").mkdir()
    (root / "café").mkdir()
    (root / "src" / "way").symlink_to(root / "migrations")
    rules = guard.rules(["не трогать: migrations/, café/"])
    full = str(root / "migrations" / "0.sql")
    nfd = unicodedata.normalize("NFD", "café")
    spelled = ["src/../migrations/0.sql", full, "MIGRATIONS/0.sql", "src/way/0.sql", f"{nfd}/menu.txt",
               str(root / nfd / "menu.txt"), *([full.upper()] if samepath.folds(root) else [])]  # fmt: skip
    for path in spelled:
        what, seen = guard.claude_call("Write", {"file_path": path}, root)
        assert guard.refusal(rules, what, seen) is not None, (path, seen)
    for fine in ("src/app.py", "migrations.txt", "cafe/menu.txt", str(root / "src" / "a.py")):
        assert guard.refusal(rules, *guard.claude_call("Write", {"file_path": fine}, root)) is None, fine


def _short(path):
    """The 8.3 name Windows keeps for a folder, when the disk keeps them and it differs."""
    buffer = ctypes.create_unicode_buffer(600)
    if not ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 600):
        return None
    name = Path(buffer.value).name
    return name if name.casefold() != path.name.casefold() else None


# --- the audit of internal errors, part 1 (step 1.5): one file changed turn after turn asks for the cause, once ---


def test_one_file_changed_turn_after_turn_asks_for_the_cause_once_and_never_stops_the_goal():
    """ВО7 (the user's word, question 2: «только разбор причины, без остановки и отката»): with one criterion - the
    tests - what fails stands at 1 until the goal is reached, so the third turn that wrote the same file was an
    investigation, and the next check that was not the last one stopped the goal - in «Песочница» the files went back
    by themselves and the work was gone. Now the third signal only asks for the cause, once a file; stopping the goal
    and going back stay with the failures that repeat."""

    def turned(fp, *files, route="continue"):
        return {**check(fp, route), "results": [{"kind": "turn", "files": list(files)}]}

    history = [turned("a", "work.txt"), turned("b", "work.txt")]
    assert guard.thrashing(history, 1, ["work.txt"]) == ("work.txt", 3)
    assert guard.signal(history, "c", 1, 3, "work.txt")[0] == "investigate"
    history += [turned("c", "work.txt", route="investigate"), check(None, "investigated")]
    edited, edits = guard.thrashing(history, 1, ["work.txt"])  # the fix after the look writes the file again
    assert guard.signal(history, "d", 1, edits, edited) is None  # before: «blocked» - the human, or the files back
    assert guard.looked_into(history) == {"work.txt"} and (edited, edits) == ("", 0)
    history.append(turned("d", "work.txt", "other.py"))
    history.append(turned("e", "work.txt", "other.py"))
    edited, edits = guard.thrashing(history, 1, ["work.txt", "other.py"])
    assert (edited, edits) == ("other.py", 3)  # another file is asked about too - once as well
    assert guard.signal(history, "f", 1, edits, edited)[0] == "investigate"
    history += [turned("f", "work.txt", "other.py", route="investigate"), check(None, "investigated")]
    assert guard.looked_into(history) == {"work.txt", "other.py"}
    assert guard.thrashing(history, 1, ["work.txt", "other.py"]) == ("", 0)
    # the failures that repeat stop the goal as before, a file looked into or not
    history += [turned("g", "work.txt")]
    assert guard.signal(history, "g", 1, 0)[0] == "investigate"
    history += [turned("g", "work.txt", route="investigate"), check(None, "investigated")]
    assert guard.signal(history, "g", 1, 0)[0] == "blocked"
    # an investigation the same failure asked for is not the file's: the file may still be asked about
    same = [turned("a", "x.py"), turned("a", "x.py", route="investigate"), check(None, "investigated")]
    assert guard.looked_into(same) == set() and guard.thrashing(same, 1, ["x.py"]) == ("x.py", 3)
