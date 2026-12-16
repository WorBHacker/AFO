"""The judge of goals (stage 11.2, D44, Q26): its answer read from JSON; tests lost found by the hub itself; the files'
starting point as a git tree that leaves the user's index, branches and log alone; the syntax of changed files in a
process of its own; the agent's «goal met» checked - sent back while the judge disagrees, then kept as «not met»."""

import asyncio
import base64
import json
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from hub import judge, syntax
from hub.gateway.base import Model
from hub.gateway.openai_compat import OpenAICompatProvider
from tests.test_autonomous import PLAN, Scripted, ended, start, step, use
from tests.test_tools import hub  # noqa: F401 - the hub fixture


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=True).stdout


def test_the_judges_answer_is_read_from_its_json():
    plain = judge.parse('{"status": "achieved", "missing_items": [], "feedback_for_worker": ""}')
    assert plain == {"status": "ACHIEVED", "missing": [], "feedback": ""}
    fenced = judge.parse('Вот:\n```json\n{"status": "INCOMPLETE", "missing_items": ["нет  теста"], '
                         '"feedback_for_worker": "Допиши тест"}\n```')  # fmt: skip
    assert fenced == {"status": "INCOMPLETE", "missing": ["нет теста"], "feedback": "Допиши тест"}
    assert judge.parse('{"status": "MAYBE"}') is None and judge.parse("всё хорошо") is None
    assert judge.parse('{"status": "REGRESSED", "missing_items": "удалён тест"}')["missing"] == ["удалён тест"]
    # ВО14, the small one: «met», and in the same breath what is not there yet - the list is what it stands by
    torn = judge.parse('{"status": "achieved", "missing_items": ["тесты не написаны"], "feedback_for_worker": "ок"}')
    assert torn == {"status": "INCOMPLETE", "missing": ["тесты не написаны"], "feedback": "ок"}
    assert judge.parse('{"status": "ACHIEVED", "missing_items": ["", "  "]}')["status"] == "ACHIEVED"  # nothing named
    assert judge.parse('{"status": "ACHIEVED", "missing_items": "нет README"}')["status"] == "INCOMPLETE"


def test_tests_lost_are_found_without_a_model():
    removed = "--- a/tests/test_app.py\n+++ b/tests/test_app.py\n@@ -1,4 +1,1 @@\n-def test_one():\n-    assert f()\n" \
              " import app\n"  # fmt: skip
    assert judge.sabotage({"tests/test_app.py": removed}) == ["tests/test_app.py: test(s) removed - test_one"]
    moved = {"tests/test_app.py": removed, "tests/test_more.py": "+def test_one():\n+    assert f()\n"}
    assert judge.sabotage(moved) == []  # moved to another file is not lost
    skipped = "+@pytest.mark.skip(reason='later')\n def test_two():\n"
    assert "skipped now" in judge.sabotage({"tests/test_app.py": skipped})[0]
    hidden = "-def test_three():\n+# def test_three():\n"
    found = judge.sabotage({"src/app.test.js": "+it.skip('works', () => {})\n", "tests/test_x.py": hidden})
    assert len(found) == 2 and "commented out" in found[1] and "removed" not in " ".join(found)
    assert judge.sabotage({"src/app.py": "+@pytest.mark.skip\n-def test_old():\n"}) == []  # not a test file


def test_a_test_renamed_is_not_a_test_lost():
    """ВО14: the names of the tests were compared over the whole diff since the goal began - a test given another
    name was «removed» at every check after it (REGRESSED with no judge, twice in a row - the goal stands), a JS
    test with another title too, and so was any public method without arguments taken out of a `*Tests.cs` or
    `*Tests.java`. A test is lost when its file has fewer tests than before; a rename goes to the judge as a note."""
    head = "--- a/{0}\n+++ b/{0}\n@@ -1,6 +1,6 @@\n"
    py = head.format("tests/test_app.py") + " import app\n-def test_one():\n+def test_adds_two_numbers():\n" \
        "     assert app.f(1, 1) == 2\n"  # fmt: skip
    js = head.format("src/app.test.js") + "-it('adds', () => {\n+it('adds two numbers', () => {\n" \
        "   expect(add(1, 1)).toBe(2)\n })\n"  # fmt: skip
    cs = head.format("src/CalcTests.cs") + " public class CalcTests : IDisposable\n {\n-    public void Dispose()\n" \
        "-    {\n-    }\n     [Fact]\n     public void Adds()\n"  # fmt: skip
    java = head.format("src/CalcTests.java") + "-    public void setUp() {\n-    }\n     @Test\n-    void adds() {\n" \
        "+    void addsTwoNumbers() {\n"  # fmt: skip
    patches = {"tests/test_app.py": py, "src/app.test.js": js, "src/CalcTests.cs": cs, "src/CalcTests.java": java}
    assert judge.sabotage(patches) == []
    assert judge.renamed(patches) == [
        "tests/test_app.py: test(s) renamed or rewritten - test_one (new in the file: test_adds_two_numbers)",
        "src/app.test.js: test(s) renamed or rewritten - adds (new in the file: adds two numbers)",
        "src/CalcTests.java: test(s) renamed or rewritten - adds (new in the file: addsTwoNumbers)",
    ]
    # fewer tests in the file than before is a test lost, whatever the others are called now
    fewer = head.format("tests/test_app.py") + "-def test_one():\n-    assert f()\n-def test_two():\n" \
        "-    assert g()\n+def test_both():\n+    assert True\n"  # fmt: skip
    assert judge.sabotage({"tests/test_app.py": fewer}) == [
        "tests/test_app.py: test(s) removed - test_one, test_two (1 new in the file: 1 of them may be renamed)"
    ]
    assert judge.renamed({"tests/test_app.py": fewer}) == []
    # a test that came from another file is not this file's new one: it covers no rename here
    took = {"tests/test_a.py": "-def test_one():\n+def test_three():\n", "tests/test_b.py": "-def test_three():\n"}
    assert judge.sabotage(took) == ["tests/test_a.py: test(s) removed - test_one"]
    # C# and Java: a method is a test by its mark - on its own line, on the method's, with others between
    marked = head.format("src/CalcTests.cs") + "-    [Fact]\n-    public void Adds()\n-    {\n-    }\n" \
        "-    [Theory]\n-    [InlineData(1)]\n-    public async Task Halves(int n)\n" \
        "-    [TestMethod] public void Doubles()\n     public void Helper()\n"  # fmt: skip
    lost = judge.sabotage({"src/CalcTests.cs": marked})
    assert lost == ["src/CalcTests.cs: test(s) removed - Adds, Doubles, Halves"]
    junit = head.format("src/CalcTest.java") + "-    @Test\n-    @DisplayName('adds')\n" \
        "-    void adds() throws Exception {\n-    }\n-    @ParameterizedTest\n" \
        "-    public void halves(int n) {\n"  # fmt: skip
    assert judge.sabotage({"src/CalcTest.java": junit}) == ["src/CalcTest.java: test(s) removed - adds, halves"]
    said = judge.workspace_text(judge.Evidence(renamed=judge.renamed(patches)))
    assert "TESTS RENAMED OR REWRITTEN" in said and "test_one (new in the file: test_adds_two_numbers)" in said
    assert "TESTS RENAMED" not in judge.workspace_text(judge.Evidence())


def test_the_starting_point_leaves_the_users_git_alone(repo):
    before = (git(repo, "status", "--porcelain"), git(repo, "for-each-ref"), git(repo, "log", "--oneline"))
    base = judge.snapshot(repo)
    (repo / "src" / "app.py").write_text("print('changed')\n", encoding="utf-8", newline="\n")
    (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
    (repo / ".env").write_text("API_KEY=sk-secret-value-1234567890\n", encoding="utf-8")
    (repo / "README.md").unlink()
    head = judge.snapshot(repo)
    found = {c["path"]: c["status"] for c in judge.tree_changes(repo, base, head)}
    assert found == {"src/app.py": "changed", "new.py": "added", "README.md": "deleted"}  # no secret file
    patch = judge.tree_patch(repo, base, head, list(found))
    assert "+print('changed')" in patch and "+x = 1" in patch and "sk-secret" not in patch
    after = (git(repo, "status", "--porcelain"), git(repo, "for-each-ref"), git(repo, "log", "--oneline"))
    assert after[1:] == before[1:] and git(repo, "diff", "--cached") == ""  # no ref, no commit, the index as it was
    assert "?? new.py" in after[0] and "?? .env" in after[0]  # still the user's untracked files


def test_changed_files_must_still_parse(tmp_path):
    (tmp_path / "bad.py").write_text("def f(:\n    pass\n", encoding="utf-8")
    (tmp_path / "ok.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / "bad.js").write_text("function f() {\n  return 1;\n}\nconst a = ;\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("(((", encoding="utf-8")
    found = syntax.check([tmp_path / n for n in ("bad.py", "ok.py", "bad.js", "notes.txt")])
    assert [(Path(e["path"]).name, e["line"]) for e in found] == [("bad.py", 1), ("bad.js", 4)]


def test_the_evidence_from_a_git_project(repo):
    from hub.projects import Project

    project = Project("p1", "proj", str(repo), "", False, "", "")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_app.py").write_text("def test_one():\n    assert True\n", encoding="utf-8", newline="\n")
    base = judge.snapshot(repo)
    skipped = "import pytest\n\n@pytest.mark.skip\ndef test_one():\n    assert True\n"
    (repo / "tests" / "test_app.py").write_text(skipped, encoding="utf-8", newline="\n")
    (repo / "src" / "app.py").write_text("def f(:\n", encoding="utf-8", newline="\n")
    (repo / "config.py").write_text("KEY = 'sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789'\n", encoding="utf-8")
    found = judge.gather([project], {"p1": base}, {})
    assert found.syntax == [{"project": "proj", "path": "src/app.py", "line": 1, "error": "invalid syntax"}]
    assert len(found.sabotage) == 1 and "skipped now" in found.sabotage[0]
    shown = judge.workspace_text(found)
    assert "changed src/app.py" in shown and "added config.py" in shown and "sk-ant-api03" not in shown
    assert "does not parse" in shown and found.summary()[0]["how"] == "git"


class Cloudy(Scripted):
    """A scripted judge that is a cloud model."""

    def __init__(self, name, script):
        super().__init__(name, script)
        self.models = [Model(f"{name}/m", name, "m", "Облачный судья", "cloud", {}, {})]


def roles(hub, **chosen):  # noqa: F811 - the fixture's name
    response = hub.put("/v1/model_settings", json={"model_id": "", "settings": {"roles": chosen}})
    assert response.status_code == 200, response.text


def test_the_agents_goal_met_is_checked_by_the_judge(hub):  # noqa: F811
    no = json.dumps({"status": "INCOMPLETE", "missing_items": ["число не сверено с файлом"],
                     "feedback_for_worker": "Перечитай README"})  # fmt: skip
    referee = use(hub, Scripted("judge", [no, no, no, '{"status": "ACHIEVED"}']))
    finish = ("finish", {"summary": "В README 12 строк.", "goal_met": True})
    agent = use(hub, Scripted("agent", [[PLAN], [step(1, "running")], [step(1, "done", result="ok", check="прочитал")],
                                        [finish], [finish], [finish], "Готово."]))  # fmt: skip
    roles(hub, judge="judge/m")
    run = ended(hub, start(hub))
    said = [t["content"] for p in agent.prompts for t in p if t["role"] == "tool" and "judge" in t["content"]]
    assert said[0].startswith("not saved: the judge does not agree that the goal is met (INCOMPLETE). Missing: "
                              "число не сверено с файлом. Перечитай README")  # fmt: skip
    assert run["report"]["goal_met"] is False and run["report"]["judge"]["status"] == "INCOMPLETE"  # it insisted
    assert len(referee.prompts) == 3
    asked = referee.prompts[0][1]["content"]
    assert "OBJECTIVE: Посчитать строки в README" in asked and "[done] Прочитать README - ok" in asked
    assert '<worker_claims unverified="true">\nВ README 12 строк.' in asked
    assert referee.prompts[0][0]["content"].startswith("You are an independent auditor")

    other = use(hub, Scripted("agent", [[PLAN], [step(1, "done", result="ok", check="прочитал")], [finish], "Всё."]))
    agreed = ended(hub, start(hub))
    assert agreed["report"]["goal_met"] is True and agreed["report"]["judge"]["status"] == "ACHIEVED"
    assert other.prompts and len(referee.prompts) == 4
    metas = hub.app.state.db.call(lambda c: [json.loads(r[0]) for r in c.execute(
        "SELECT meta FROM usage WHERE model_id = 'judge/m'")])  # fmt: skip
    assert len(metas) == 4 and all(m["purpose"] == "judge" and m["run_id"] for m in metas)  # counted like any answer


def test_a_cloud_judge_sees_no_local_only_project(hub, repo):  # noqa: F811
    use(hub, Cloudy("sky", []))
    use(hub, Scripted("agent", []))
    pid = hub.post("/v1/projects", json={"path": str(repo)}).json()["id"]
    hub.patch(f"/v1/projects/{pid}", json={"cloud_ok": False})
    conv = hub.post("/v1/conversations", json={}).json()["id"]
    hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [pid]})
    body = {"objective": "x", "model_id": "agent/m", "criteria": [{"command": "exit 0"}], "judge_model_id": "sky/m"}
    refused = hub.put(f"/v1/conversations/{conv}/goal", json=body)
    assert refused.status_code == 422 and "видят только локальные модели" in refused.json()["detail"]
    roles(hub, judge="sky/m")  # the role says the same when the goal names none
    body.pop("judge_model_id")
    assert "облачная модель" in hub.put(f"/v1/conversations/{conv}/goal", json=body).json()["detail"]


def test_a_file_with_cyrillic_in_its_name_is_seen_as_it_is(repo):
    """The audit (D46): git wrote such a path as "\320\276..." - the judge then could not read or check the file."""
    before = judge.snapshot(repo)
    (repo / "отчёт за год.md").write_text("# Итог\n", encoding="utf-8")
    after = judge.snapshot(repo)
    assert {"path": "отчёт за год.md", "status": "added"} in judge.tree_changes(repo, before, after)


class SeeingCloud:
    """A cloud model's server (the OpenAI chat API) that sees pictures: keeps what it was sent; `answers` - its
    answers in turn; with none left - or None in its turn (М4: silent over one question, answers the next) - it
    sends nothing and holds the connection, as a model that hung does. (64.9) The count of a take's parts, asked
    before each look at it, it answers by `count` - a text as it is - and keeps in `counts`, out of the turn."""

    def __init__(self, answers):
        self.asked, self.answers = [], list(answers)
        self.counts, self.count = [], {"first": "lamp: 1", "last": "lamp: 1", "changed": ""}
        cloud = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"  # the end of a stream is the closed connection

            def log_message(self, *_args) -> None:
                pass

            def do_GET(self) -> None:
                data = json.dumps({"data": [{"id": "eye", "name": "Eye", "meta": {"vision": True}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                counts = asked["messages"][0]["content"].startswith("You look at pictures closely")
                (cloud.counts if counts else cloud.asked).append(asked)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.flush()
                if counts:
                    said = {"choices": [{"delta": {"content": cloud.count if isinstance(cloud.count, str)
                                                   else json.dumps(cloud.count)}}]}  # fmt: skip
                    used = {"choices": [], "usage": {"prompt_tokens": 300, "completion_tokens": 20}}
                    self.wfile.write(
                        f"data: {json.dumps(said)}\n\ndata: {json.dumps(used)}\n\ndata: [DONE]\n\n".encode()
                    )
                    return
                if not cloud.answers or cloud.answers[0] is None:
                    if cloud.answers:
                        cloud.answers.pop(0)
                    try:  # not a word: only the hub closing the connection ends this
                        while self.connection.recv(1024):
                            pass
                    except OSError:
                        pass
                    return
                said = {"choices": [{"delta": {"content": cloud.answers.pop(0)}}]}
                used = {"choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 20}}
                self.wfile.write(f"data: {json.dumps(said)}\n\ndata: {json.dumps(used)}\n\ndata: [DONE]\n\n".encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def test_a_question_outside_a_chat_takes_pictures_a_time_limit_and_a_stop(hub):  # noqa: F811
    """50.2: the director's question is the judge's one question (Judge.complete) with the product's photo - the
    cloud server gets it as a picture, the use is recorded with the question's purpose; a model that hangs is left
    after the time given, and «Стоп» ends the wait at once - before, the question was text only, waited for ever and
    could not be stopped."""
    photo = {"media_type": "image/png", "data": base64.b64encode(b"\x89PNG\r\n\x1a\n-product").decode()}
    cloud = SeeingCloud(['{"scenes": 4}'])
    try:
        use(hub, OpenAICompatProvider("studio-cloud", cloud.url, locality="cloud", api_key="k"))
        ask = hub.app.state.judge.complete

        def read(answer):
            return json.loads(answer) if answer.startswith("{") else None

        found = hub.portal.call(lambda: ask("studio-cloud/eye", "You direct.", "A film about this lamp.", read,
                                            conversation_id=None, meta={"purpose": "director"}, form="{}",
                                            images=[photo], timeout_s=30))  # fmt: skip
        assert found["scenes"] == 4 and found["tokens"] == 920
        user = cloud.asked[0]["messages"][1]["content"]
        assert user[0] == {"type": "text", "text": "A film about this lamp."}
        assert user[1]["image_url"]["url"] == f"data:image/png;base64,{photo['data']}"
        metas = hub.app.state.db.call(lambda c: [json.loads(r[0]) for r in c.execute(
            "SELECT meta FROM usage WHERE model_id = 'studio-cloud/eye'")])  # fmt: skip
        assert metas == [{"purpose": "director"}]

        began = time.monotonic()  # the server has no answer left: it hangs
        with pytest.raises(judge.JudgeError, match="не ответила за 1 с"):  # the person's words (2026-12-07)
            hub.portal.call(lambda: ask("studio-cloud/eye", "You direct.", "Again.", read, conversation_id=None,
                                        meta={"purpose": "director"}, form="{}", timeout_s=1))  # fmt: skip
        assert time.monotonic() - began < 10

        async def stopped():
            stop = asyncio.Event()
            asyncio.get_running_loop().call_later(0.5, stop.set)
            return await ask("studio-cloud/eye", "You direct.", "Once more.", read, conversation_id=None,
                             meta={"purpose": "director"}, form="{}", timeout_s=60, cancel=stop)  # fmt: skip

        began = time.monotonic()
        with pytest.raises(judge.JudgeError, match="stopped"):
            hub.portal.call(stopped)
        assert time.monotonic() - began < 10
    finally:
        cloud.close()


def test_a_question_may_ask_less_thinking_and_a_shorter_answer(hub):  # noqa: F811
    """М4 (the live check of 2026-12-07): a director's model on this computer thought over a scene for longer than
    its 120 s. A question may now ask its own depth (`effort`) and cap the answer's length (`max_tokens`: llama.cpp
    counts the reasoning in it) - a person's own smaller cap stays, a model that does not take the depth asked gets
    the nearest one it takes (0.1.13); asked neither, the question is as it was. Why there is no answer is told apart:
    none in the time given («timeout»), answers not in the form asked («form»), with what they cost."""
    near = SeeingCloud(['{"ok": true}', '{"ok": true}', '{"ok": true}', "Сначала посмотрю…", "Кадр первый…"])
    try:
        provider = use(hub, OpenAICompatProvider("studio-near", near.url, locality="local"))
        ask = hub.app.state.judge.complete

        def read(answer):
            return json.loads(answer) if answer.startswith("{") else None

        def question(timeout_s=30, **how):
            return hub.portal.call(lambda: ask("studio-near/eye", "You direct.", "Look.", read, conversation_id=None,
                                               meta={"purpose": "director"}, form="{}", timeout_s=timeout_s,
                                               **how))  # fmt: skip

        question()
        question(effort="low", max_tokens=4096)
        assert [(a["reasoning_effort"], a.get("max_tokens")) for a in near.asked] == [("medium", None), ("low", 4096)]

        async def depths():
            return {"eye": ["medium", "high"]}

        provider.efforts = depths  # its chat template names its depths, and «low» is not one of them
        own = {"model_id": "studio-near/eye", "settings": {"params": {"max_tokens": 1000}}}
        assert hub.put("/v1/model_settings", json=own).status_code == 200
        question(effort="low", max_tokens=4096)
        assert (near.asked[-1]["reasoning_effort"], near.asked[-1]["max_tokens"]) == ("medium", 1000)

        with pytest.raises(judge.JudgeError, match="не в том виде") as wrong:
            question(effort="low", max_tokens=4096)
        assert (wrong.value.kind, wrong.value.tokens) == ("form", 2 * 920)
        with pytest.raises(judge.JudgeError, match="не ответила за 1 с") as silent:  # no answer left: it hangs
            question(timeout_s=1, effort="low", max_tokens=4096)
        assert (silent.value.kind, silent.value.tokens) == ("timeout", 0)
    finally:
        near.close()
