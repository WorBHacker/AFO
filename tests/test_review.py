"""Stage 91: «Проверить изменения» on a real git project - a note at its line stays there, one at a line the diff does
not show goes to its file, a secret file - its lines and its name - never reaches the model, the count is honest
(91.1); the commit message in the language of the project's history, asked again when it is not, with no co-author
line whatever the model wrote (91.2); a cloud model refused for a project closed to the cloud, the chat's model when
the role is not chosen (В3); the window: the check, its notes, a note's line marked in the viewer, the text copied,
«Обсудить в чате» (91.3). The real hub and git; the model answers by its script."""

from __future__ import annotations

import json
import subprocess
import time

import pytest

from hub import review
from hub.gateway.base import Model, StreamEvent
from tests.test_tools import WS_HOST, hub  # noqa: F401 - the real hub
from tests.test_ui import qapp  # noqa: F401 - offscreen: the window's test does not show on the user's screen

PLANTED = "    return price - tax  # planted: minus where a plus belongs\n"


class Reviewer:
    """A model that reviews by its script: the notes for each file by its name, the commit messages in turn."""

    def __init__(self, name="rev", locality="local", notes=None, messages=None):
        self.name = name
        self.models = [Model(f"{name}/m", name, "m", name.title(), locality, {}, {})]
        self.notes = notes or {}
        self.messages = list(messages or [])
        self.asked: list[list[dict]] = []

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None, **more):
        self.asked.append(messages)
        if messages[0]["content"] == review.COMMIT_SYSTEM:
            answer = self.messages.pop(0) if self.messages else json.dumps({"subject": "Правка", "body": ""})
        else:
            path = messages[1]["content"].split("\n", 1)[0].removeprefix("File: ")
            answer = json.dumps({"notes": self.notes.get(path, [])}, ensure_ascii=False)
        yield StreamEvent("content", answer)
        yield StreamEvent("end", usage={"input_tokens": 10, "output_tokens": 5}, stop_reason="end_turn")


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           "-c", "core.autocrlf=false", *args], capture_output=True, text=True, check=True,
                          encoding="utf-8").stdout  # fmt: skip


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def project(tmp_path):
    """A repository whose history is in Russian; then a planted error, a changed file, a changed secret, a new file."""
    root = tmp_path / "shop"
    lines = [f"# строка {n}\n" for n in range(1, 9)]
    write(root / "price.py", "def total(price, tax):\n" + "".join(lines) + "    return price + tax\n")
    write(root / "util.py", "def twice(x):\n    return x * 2\n")
    write(root / ".env", "TOKEN=old\n")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "Первый вариант магазина")
    write(root / "util.py", "def twice(x):\n    return 2 * x\n")
    git(root, "commit", "-qam", "Удвоение переписано понятнее")
    write(root / "price.py", "def total(price, tax):\n" + "".join(lines) + PLANTED)
    write(root / "util.py", "def twice(x):\n    return 2 * x\n\n\ndef half(x):\n    return x / 2\n")
    write(root / ".env", "TOKEN=very-secret-value-31337\n")
    write(root / "notes_new.py", "TODO = 'новый файл'\n")
    return root


def use(hub, provider):  # noqa: F811
    hub.app.state.gateway.register(provider)
    hub.portal.call(hub.app.state.gateway.sync_catalog)
    return provider


def roles(hub, **chosen):  # noqa: F811
    response = hub.put("/v1/model_settings", json={"model_id": "", "settings": {"roles": chosen}})
    assert response.status_code == 200, response.text


def reviewed(hub, pid, timeout=30.0):  # noqa: F811
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        state = hub.get(f"/v1/projects/{pid}/review").json()
        if not state["running"] and state["review"]:
            return state["review"]
        time.sleep(0.05)
    raise AssertionError("the check did not end")


def test_the_diff_numbered_by_the_new_lines():
    section = ("diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -3,3 +3,4 @@ def f():\n x = 1\n-y = 2\n+y = 3\n"
               "+z = 4\n w = 5\n\\ No newline at end of file\n")  # fmt: skip
    text, shown = review.numbered(section)
    assert shown == {3, 4, 5, 6}
    assert "    4 + y = 3" in text and "      - y = 2" in text and "    6   w = 5" in text
    assert review.without_trailers("Тело\n\nCo-Authored-By: Claude <noreply@anthropic.com>\n") == "Тело"
    long = "Исправлен расчёт итоговой суммы заказа с учётом налога и скидки постоянного покупателя"
    assert len(review.subject_of(long)) <= 72 and review.subject_of(long).endswith("скидки")


def test_notes_at_their_lines_a_secret_never_shown_and_the_message(hub, tmp_path):  # noqa: F811
    """91.1 + 91.2: the planted error's note stays at its line, a note at a line outside the diff goes to the file;
    the secret file is in no request, by its lines or its name, and is said not checked; the commit message - first
    in English, asked again, then in Russian as the history is - comes without the co-author line it was written
    with."""
    root = project(tmp_path)
    english = json.dumps({"subject": "Fix the total", "body": "Plus, not minus."})
    russian = json.dumps({"subject": "Исправлен итог заказа", "body": "Сложение вместо вычитания.\n\n"
                          "Co-Authored-By: Claude <noreply@anthropic.com>"}, ensure_ascii=False)  # fmt: skip
    notes = {"price.py": [{"line": 10, "kind": "error", "text": "Вычитание вместо сложения"},
                          {"line": 99, "kind": "warning", "text": "Где-то не здесь"}]}  # fmt: skip
    rev = use(hub, Reviewer(notes=notes, messages=[english, russian]))
    roles(hub, review="rev/m")
    pid = hub.post("/v1/projects", json={"path": str(root)}).json()["id"]
    started = hub.post(f"/v1/projects/{pid}/review", json={})
    assert started.status_code == 202, started.text
    found = reviewed(hub, pid)
    at_line = [n for n in found["notes"] if n["path"] == "price.py"]
    assert {(n["line"], n["text"]) for n in at_line} == {(10, "Вычитание вместо сложения"), (0, "Где-то не здесь")}
    assert (found["checked"], found["total"]) == (3, 4)
    assert found["left"] == [{"path": ".env", "why": "секретный файл — модели не показывается"}]
    sent = json.dumps(rev.asked, ensure_ascii=False)
    assert "very-secret-value-31337" not in sent and ".env" not in sent and "TOKEN" not in sent
    assert "notes_new.py" in sent  # the new file git does not follow yet: checked too
    assert found["subject"] == "Исправлен итог заказа" and found["body"] == "Сложение вместо вычитания."
    asked_again = rev.asked[-1]
    assert len(asked_again) == 4 and "Russian" in asked_again[3]["content"]
    assert "Удвоение переписано понятнее" in asked_again[1]["content"]  # the history's subjects were shown
    assert hub.post(f"/v1/projects/{pid}/review", json={}).status_code == 202  # again: the last result replaced


def test_a_cloud_model_refused_for_a_closed_project_and_the_chats_model(hub, tmp_path):  # noqa: F811
    """В3 and D10: a cloud reviewer for a project closed to the cloud - refused in words; no role chosen - the chat's
    model checks; nothing changed - said."""
    root = project(tmp_path)
    use(hub, Reviewer("sky", "cloud"))
    local = use(hub, Reviewer("ground"))
    pid = hub.post("/v1/projects", json={"path": str(root)}).json()["id"]
    hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": False})
    roles(hub, review="sky/m")
    refused = hub.post(f"/v1/projects/{pid}/review", json={})
    assert refused.status_code == 403 and "облачная модель" in refused.json()["detail"]
    roles(hub, chat="ground/m")
    assert hub.post(f"/v1/projects/{pid}/review", json={}).json()["model"] == "Ground"
    reviewed(hub, pid)
    assert local.asked
    git(root, "add", ".")
    git(root, "commit", "-qm", "Всё сохранено")
    nothing = hub.post(f"/v1/projects/{pid}/review", json={})
    assert nothing.status_code == 422 and "изменений нет" in nothing.json()["detail"]


@pytest.mark.filterwarnings("ignore:You should not use the .timeout. argument")  # the window's client
def test_the_check_in_the_window(hub, qapp, tmp_path, monkeypatch):  # noqa: F811
    """91.3 on the real hub, the window offscreen: «Проверить изменения» - the notes come, a note opens its file with
    its line marked, the commit message is copied, «Обсудить в чате» puts the notes into a new session's input."""
    from tests.test_together import window_on
    from tests.test_ui import wait_until

    root = project(tmp_path)
    use(
        hub,
        Reviewer(
            notes={"price.py": [{"line": 10, "kind": "error", "text": "Вычитание вместо сложения"}]},
            messages=[json.dumps({"subject": "Исправлен итог", "body": "Сложение."}, ensure_ascii=False)],
        ),
    )
    roles(hub, review="rev/m")
    pid = hub.post("/v1/projects", json={"path": str(root)}).json()["id"]
    with window_on(hub, qapp) as quick:
        app = quick.controller
        app.project_list.load()
        wait_until(lambda: app.project_list.find(pid) is not None)
        place = app.projects
        place.openProject(pid)
        wait_until(lambda: place.currentId == pid)
        events = []
        with hub.websocket_connect("/v1/events", headers={**dict(hub.headers), **WS_HOST}) as ws:
            ws.receive_json()
            place.startReview(False)
            wait_until(lambda: place.review["running"])
            while True:
                event = ws.receive_json()
                events.append(event)
                app.on_event(event)
                if event["type"] == "project.reviewed":
                    break
        assert any(e["type"] == "project.review" for e in events)
        result = place.review
        assert not result["running"] and result["notes"][0]["where"] == "price.py:10"
        place.openNote("price.py", 10)
        wait_until(lambda: place.file.get("path") == "price.py")
        assert place.noteLines == [10]
        copied = []
        monkeypatch.setattr(app, "_clipboard", lambda: type("Clip", (), {"setText": lambda _s, t: copied.append(t)})())
        place.copyCommit()
        assert copied == ["Исправлен итог\n\nСложение."]
        drafts = []
        app.pane.draftRestored.connect(drafts.append)
        place.discussReview()
        wait_until(lambda: bool(drafts))
        assert "price.py:10 — Вычитание вместо сложения" in drafts[0]
        assert quick.warnings == []
