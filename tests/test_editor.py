"""What VS Code reports (stage 6.6): the open file and the commands of its terminals reach the hub, its feed, and the
live state the models of an attached chat read."""

from datetime import UTC, datetime
from types import SimpleNamespace

from hub import context, editor
from tests.test_tools import hub  # noqa: F401 - the hub fixture
from tests.test_tools import project as make_project

RED = "\x1b[31m"


def test_output_becomes_plain_text():
    numbered = "".join(f"line {n}\r\n" for n in range(40))
    raw = f"{RED}FAILED\x1b[0m tests/test_a.py\r\n" + numbered + "\x1b]633;D;1\x07\n\n"  # colours, CRs, a VS Code mark
    out = editor.plain_output(raw + "token sk-ant-api03-" + "k" * 40 + "\n")
    lines = out.splitlines()
    assert len(lines) == editor.OUTPUT_LINES and "\x1b" not in out and "\r" not in out
    assert lines[-1] == "token [REDACTED]" and lines[0] == "line 18"


def test_the_project_a_path_is_in():
    outer = SimpleNamespace(id="o", root="D:\\Work")
    inner = SimpleNamespace(id="i", root="D:\\Work\\app")
    assert editor.project_of("d:/work/APP/src/main.py", [outer, inner]) == (inner, "src/main.py")
    assert editor.project_of("D:\\Work\\notes.md", [outer, inner]) == (outer, "notes.md")
    assert editor.project_of("D:\\Work\\app", [outer, inner]) == (inner, "")
    assert editor.project_of("D:\\Workshop\\x.py", [outer, inner]) == (None, "")


def test_what_vs_code_reports(hub, repo):  # noqa: F811
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    shown = hub.post("/v1/editor/focus", json={"path": str(repo / "src" / "app.py"), "line": 3}).json()
    assert shown["project_id"] == pid and shown["rel"] == "src/app.py" and shown["line"] == 3
    assert hub.app.state.editor.open_in(pid) == "src/app.py:3"
    hub.app.state.editor._focus["at"] -= editor.FOCUS_FRESH_S + 1
    assert hub.app.state.editor.open_in(pid) == ""  # reported over an hour ago: not "open now"

    failed = {"terminal": "pwsh", "cwd": str(repo), "command": "pytest  -q", "exit_code": 1,
              "output": f"{RED}E   assert 1 == 2\x1b[0m\r\n1 failed\r\n", "duration_s": 2.345}  # fmt: skip
    payload = hub.post("/v1/editor/command", json=failed).json()
    assert payload["command"] == "pytest -q" and payload["output"] == "E   assert 1 == 2\n1 failed"
    assert payload["project"] == repo.name and payload["duration_s"] == 2.3
    hub.post("/v1/editor/command", json={"cwd": "C:\\Elsewhere", "command": "dir", "exit_code": 0})
    listed = hub.get("/v1/editor").json()
    assert [c["command"] for c in listed["commands"]] == ["dir", "pytest -q"]
    assert listed["commands"][1]["project_id"] == pid and listed["commands"][0]["project_id"] is None
    feed = hub.get("/v1/feed", params={"types": "editor.command", "project_id": pid}).json()["events"]
    assert [e["payload"]["command"] for e in feed] == ["pytest -q"]


def test_an_invalid_request_is_answered_without_what_was_sent_and_half_a_smiley_is_no_crash(hub):  # noqa: F811
    """ВО56: FastAPI's answer to a request that does not fit repeats what was sent (`input`) - a secret typed into a
    wrong field came back and went into the client's log; and with half a smiley in it (the extension cut a
    command's output by UTF-16 units) the answer itself could not be written: 500 with a stack, the report lost.
    Now the answer says where and what is wrong, never the value; half a smiley is refused in words, 422."""
    secret = "sk-THE-SECRET-0123456789"
    wrong = hub.post("/v1/editor/command", json={"command": 5, "cwd": secret, "exit_code": secret})
    assert wrong.status_code == 422 and secret not in wrong.text
    said = wrong.json()["detail"]
    assert {tuple(e["loc"]) for e in said} == {("body", "command"), ("body", "exit_code")}
    assert all(set(e) == {"type", "loc", "msg"} for e in said)

    def raw(body: bytes):
        return hub.post("/v1/editor/command", content=body, headers={"Content-Type": "application/json"})

    half = raw(b'{"cwd": "C:\\\\p", "command": "ls", "exit_code": 0, "output": "ok \\ud83d"}')
    assert half.status_code == 422 and half.json()["detail"][0]["loc"] == ["body", "output"]
    both = raw(b'{"cwd": "C:\\\\p", "command": 7, "exit_code": 0, "output": "ok \\ud83d"}')  # two things wrong
    assert both.status_code == 422 and len(both.json()["detail"]) == 2
    whole = raw(b'{"cwd": "C:\\\\p", "command": "ls", "exit_code": 0, "output": "ok \\ud83d\\ude00"}')
    assert whole.status_code == 200 and whole.json()["output"] == "ok \U0001f600"  # both halves: a smiley


def test_the_live_state_tells_the_model(repo):
    project = make_project(repo)
    event = {"ts": datetime.now(UTC).isoformat(), "type": "editor.command",
             "payload": {"command": "pytest -q", "exit_code": 1, "output": "E   assert 1 == 2\n1 failed"}}  # fmt: skip
    text = context.live_layer(project, processes=[], terminals=[], events=[event], now=datetime.now(UTC),
                              editor_file="src/app.py:3")  # fmt: skip
    assert "VS Code: the user has src/app.py:3 open" in text
    assert "VS Code terminal: `pytest -q` exited with code 1\n    | E   assert 1 == 2\n    | 1 failed" in text
