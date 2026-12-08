"""Links between projects (stage 3, D25): evidence, proposals and the user's choices, the map, a chat's context."""

import asyncio
import time

import pytest
from starlette.testclient import TestClient

from common.paths import data_paths
from hub import context, links
from hub.auth import create_client
from hub.gateway.base import Model, StreamEvent
from hub.limits import limit
from hub.links import LinkError
from hub.projects import Project
from hub.server import create_app
from hub.settings import HubSettings


def project(root, pid, cloud_ok=True):
    return Project(id=pid, name=root.name, path=str(root), description="", cloud_ok=cloud_ok, created_at="",
                   updated_at="")  # fmt: skip


@pytest.fixture
def pair(tmp_path):
    front, back = tmp_path / "front", tmp_path / "back"
    (front / "src").mkdir(parents=True)
    back.mkdir()
    (back / "pyproject.toml").write_text('[project]\nname = "back-api"\nversion = "1"\n', encoding="utf-8")
    sources = '[tool.uv.sources]\nback-api = { path = "../back" }\n'
    (front / "pyproject.toml").write_text(
        '[project]\nname = "front"\ndependencies = ["back-api>=1"]\n' + sources, encoding="utf-8"
    )
    (front / "docker-compose.yml").write_text("services:\n  api:\n    build: ../back\n", encoding="utf-8")
    for root, port in ((front, 8000), (back, 8123)):  # the same database and queue; PORT is everyday, not evidence
        (root / ".env.example").write_text(f"DATABASE_URL=\nREDIS_URL=\nPORT={port}\n", encoding="utf-8")
    (front / "src" / "client.py").write_text("BASE = 'http://localhost:8123/api'\n", encoding="utf-8")
    (front / "README.md").write_text("Start back first: http://localhost:8123\n", encoding="utf-8")  # code wins
    return project(front, "f"), project(back, "b")


def test_evidence(pair, tmp_path):
    front, back = pair
    kinds = {}
    for p in links.scan([front, back], {"b": {8123: "python.exe"}}):
        kinds[(p["a_id"], p["b_id"], p["kind"])] = p["evidence"]
    # nothing points from back to front; sharing is one proposal per pair
    assert set(kinds) == {("f", "b", "uses"), ("f", "b", "deploys_with"), ("b", "f", "shares")}
    shared = "back и front называют одни и те же настройки окружения: DATABASE_URL, REDIS_URL"
    assert kinds[("b", "f", "shares")] == [shared]
    uses = "\n".join(kinds[("f", "b", "uses")])
    assert "front/pyproject.toml:5 указывает на папку back" in uses
    assert "зависит от пакета «back-api» проекта back" in uses
    assert "front/src/client.py:1 обращается к :8123" in uses and "слушает python.exe" in uses
    assert "front/docker-compose.yml:3" in kinds[("f", "b", "deploys_with")][0]
    assert links.package_name(back) == "back-api"
    inner = tmp_path / "front" / "src"
    assert links.scan([front, project(inner, "i")], {}) == []  # a folder inside another is one tree


def test_a_comment_and_a_network_address_are_no_path(pair, tmp_path, monkeypatch):
    """ВО40: looking for a path in a dependency file, the hub took `//` for one - the comment of go.mod (`// indirect`)
    and of build.gradle, the key `"//"` of package.json: «absolute», and with its slashes taken off the hub's own
    working folder, so the project that folder lies in was «pointed at» by every such file; and the `//host/…` of an
    address (`https://host/…`) for a network folder, which was then asked of the network - two seconds a line here."""
    _front, back = pair
    odd = tmp_path / "odd"
    odd.mkdir()
    files = {
        "go.mod": "module example.com/odd\n\nrequire (\n\tgithub.com/gin-gonic/gin v1.9.1 // indirect\n)\n",
        "package.json": '{\n "//": "what this is",\n "name": "odd",\n'
        ' "homepage": "https://afo-no-such-host-1.invalid/odd/page"\n}\n',
        "build.gradle": "// the build of odd\ndependencies {\n    // implementation files('../back/lib.jar')\n}\n",
        "pyproject.toml": '[project]\nname = "odd"\n[project.urls]\n'
        'Homepage = "https://afo-no-such-host-2.invalid/odd"\nDocs = "//afo-no-such-host-3.invalid/share/docs"\n',
    }
    for name, text in files.items():
        (odd / name).write_text(text, encoding="utf-8")
    monkeypatch.chdir(back.root)  # the hub's working folder lies in a project
    began = time.monotonic()
    assert links.path_evidence(project(odd, "o"), back) == []
    assert time.monotonic() - began < 1.5, "a network address in a dependency file was asked of the network"

    there = str(back.root).replace("\\", "/")
    for name, line, paths in (
        ("go.mod", "\tgithub.com/gin-gonic/gin v1.9.1 // indirect", []),  # no `/gin-gonic/gin` of a package's name
        ("go.mod", "replace example.com/back => ../back // the local one", ["../back"]),
        ("build.gradle", "    // implementation files('../back/lib.jar')", []),  # commented out: no dependency
        ("build.gradle.kts", 'implementation(files("../back/lib.jar")) // the jar', ["../back/lib.jar"]),
        ("package.json", ' "//": "../back is next door",', []),  # JSON's way of a comment
        ("package.json", ' "back": "file:../back",', ["../back"]),
        ("package.json", ' "back": "link:../back",', ["../back"]),
        ("package.json", ' "repository": "https://github.com/user/back",', []),  # an address, and no //github.com/…
        ("pyproject.toml", 'Docs = "//server/share/back"', []),  # a network folder is not looked into
        ("pyproject.toml", f'back = {{ path = "{there}" }}', [there]),
        ("pyproject.toml", 'back = { path = "D:\\\\Work\\\\back" }', ["D:\\\\Work\\\\back"]),  # as TOML writes it
        ("requirements.txt", "-e ../back", ["../back"]),
        ("requirements.txt", "back @ file:../back ; python_version >= '3.12'", ["../back"]),
        ("docker-compose.yml", "    build: ./services/../../back", ["./services/../../back"]),
        ("setup.cfg", "url = https://example.invalid/a/../back", []),
    ):
        assert links._paths(name, line) == paths, (name, line)
    # what points at the other project is still found, a line with an address on it too
    (odd / "package.json").write_text('{"dependencies": {"back": "file:../back"}, "//": "x"}\n', encoding="utf-8")
    (odd / "go.mod").write_text("replace example.com/back => ../back // see https://example.invalid/b\n",
                                encoding="utf-8")  # fmt: skip
    found = links.path_evidence(project(odd, "o"), back)
    assert [kind for kind, _said in found] == ["uses", "uses"]
    assert "odd/package.json:1 указывает на папку back" in found[0][1] and "odd/go.mod:1" in found[1][1]


def test_a_commented_line_is_no_evidence_and_a_volume_is_cut_at_its_colon(pair, tmp_path):
    """The internal errors' audit, ВО96: a `#` comment (TOML, YAML, requirements, .gitmodules, setup.cfg's `;` too)
    and an XML comment of pom.xml named paths and packages all the same - a dependency taken out by a comment was
    «evidence» that A uses B. ВО97: a compose volume `../back:/app` was one word, `…\\back:\\app`, not inside B - the
    commonest way compose names another project's folder gave nothing. Real folders."""
    _front, back = pair
    odd = tmp_path / "odd"
    odd.mkdir()
    files = {
        "Cargo.toml": '[dependencies]\n# back = { path = "../back" }\n',
        "requirements.txt": "# -e ../back\n#back-api>=1\nhttpx  # back-api is not needed\n",
        "pyproject.toml": '[project]\nname = "odd"\n# dependencies = ["back-api"]\n',
        "setup.cfg": "[options]\n; install_requires = back-api\n",
        ".gitmodules": '# [submodule "back"]\n#\tpath = ../back\n',
        "pom.xml": "<project>\n  <!-- <dependency>\n    <systemPath>../back/x.jar</systemPath>\n"
                   "    <artifactId>back-api</artifactId>\n  </dependency> -->\n</project>\n",
        "docker-compose.yml": "services:\n  web:\n    # build: ../back\n    image: x\n",
    }  # fmt: skip
    for name, text in files.items():
        (odd / name).write_text(text, encoding="utf-8")
    assert links.path_evidence(project(odd, "o"), back) == []  # on the old code: six lines of «evidence»
    assert links.package_evidence(project(odd, "o"), back, "back-api") == []
    assert links._paths("requirements.txt", "-e ../back#egg=back-api") == ["../back#egg=back-api"]  # no space: kept

    (odd / "docker-compose.yml").write_text("services:\n  web:\n    volumes:\n      - ../back:/app\n"
                                            "      - ../back/data:/data:ro\n", encoding="utf-8")  # fmt: skip
    found = links.path_evidence(project(odd, "o"), back)
    assert [kind for kind, _said in found] == ["deploys_with"] * 2, found  # on the old code: none
    assert "odd/docker-compose.yml:4" in found[0][1] and "odd/docker-compose.yml:5" in found[1][1]
    assert links._paths("compose.yaml", "  - C:/work/back:/app:ro") == ["C:/work/back"]


def test_proposals_and_choices(pair):
    from hub.db import Database, migrate

    db = Database(data_paths().ensure().db)
    db.call(migrate)
    for p in pair:
        db.call(
            lambda c, p=p: c.execute("INSERT INTO projects (id, name, path) VALUES (?, ?, ?)", (p.id, p.name, p.path))
        )
    proposals = links.scan(list(pair), {})
    assert db.call(lambda c: links.store_proposals(c, proposals)) == 3
    assert db.call(lambda c: links.store_proposals(c, proposals)) == 0  # known already
    uses = next(link for link in db.call(links.list_links) if link["kind"] == "uses")
    confirmed = db.call(lambda c: links.update_link(c, uses["id"], status="confirmed", description="REST /api :8123"))
    assert confirmed["status"] == "confirmed" and confirmed["description"] == "REST /api :8123"
    for other in [link for link in db.call(links.list_links) if link["kind"] != "uses"]:
        db.call(lambda c, other=other: links.update_link(c, other["id"], status="rejected"))
    db.call(lambda c: links.store_proposals(c, proposals))
    assert [link["kind"] for link in db.call(links.list_links)] == ["uses"]  # rejected stays rejected, hidden
    with pytest.raises(LinkError):
        db.call(lambda c: links.update_link(c, uses["id"], kind="loves"))
    with pytest.raises(LinkError):
        db.call(lambda c: links.add_link(c, "f", "f", "uses", ""))
    manual = db.call(lambda c: links.add_link(c, "b", "f", "provides", "отдаёт API"))
    assert manual["status"] == "confirmed"
    assert db.call(lambda c: links.delete_link(c, manual["id"])) is True

    names = {"f": "front", "b": "back"}
    assert links.map_lines(db.call(links.list_links), names) == ["- front -> back: uses (REST /api :8123)"]
    local_back = [pair[0], project(pair[1].root, "b", cloud_ok=False)]
    assert "REST /api :8123" in context.map_layer(local_back, db.call(links.list_links))
    cloud_map = context.map_layer_for_cloud(local_back, db.call(links.list_links))
    assert "- front -> back: uses" in cloud_map and "REST /api" not in cloud_map
    db.close()


def test_links_looked_for_again_by_themselves(pair):
    from hub.db import Database, migrate
    from hub.events import EventBus

    class Monitor:
        def __init__(self):
            self.latest = {"b": [{"pid": 7, "name": "python.exe", "ports": [8123]},
                                 {"pid": 8, "name": "hub", "ports": [9], "hub": True}]}  # fmt: skip

    assert links.listening(Monitor().latest) == {"b": {8123: "python.exe"}}  # not the hub's own
    files = {"project_id": "f", "folders": [], "more": False}
    assert not links.matters("project.files", {**files, "changed": ["src/app.js", "README.md"]})
    assert links.matters("project.files", {**files, "changed": ["src/package.json"]})
    assert links.matters("project.files", {**files, "changed": [], "more": True})  # too many to list
    assert links.matters("port.closed", {}) and links.matters("project.moved", {})
    assert not links.matters("project.git", {}) and not links.matters("project.changed", {})

    async def main():
        db = Database(data_paths().ensure().db)
        db.call(migrate)
        for p in pair:
            db.call(lambda c, p=p: c.execute("INSERT INTO projects (id, name, path) VALUES (?, ?, ?)",
                                             (p.id, p.name, p.path)))  # fmt: skip
        bus = EventBus(db)
        heard = bus.subscribe(("links.*",))
        rescanner = links.Rescanner(bus, db, Monitor(), 0.2)
        rescanner.start()
        await asyncio.sleep(0)
        await bus.publish("project.files", {**files, "changed": ["src/app.js"]}, persist=False)
        await asyncio.sleep(0.4)
        assert heard.queue.empty()  # a file that makes no links: no look

        loop = asyncio.get_running_loop()
        began = loop.time()
        await bus.publish("project.files", {**files, "changed": ["pyproject.toml"]}, persist=False)
        for _ in range(3):  # other changes keep coming: they do not put the look off
            await asyncio.sleep(0.1)
            await bus.publish("project.files", {**files, "changed": ["src/app.js"]}, persist=False)
        event = await asyncio.wait_for(heard.queue.get(), 3)
        assert loop.time() - began < 0.45
        assert event.type == "links.proposed" and event.payload["added"] == 3
        assert {(k["a"], k["b"], k["kind"]) for k in event.payload["links"]} == {
            ("front", "back", "uses"), ("front", "back", "deploys_with"), ("back", "front", "shares")}  # fmt: skip
        uses = next(k for k in db.call(links.list_links) if k["kind"] == "uses")
        assert any("слушает python.exe" in line for line in uses["evidence"])
        assert (await asyncio.wait_for(heard.queue.get(), 1)).type == "links.changed"

        for _ in range(3):  # a port that opens and closes again: one look, after it settles
            await bus.publish("port.opened", {"project_id": "b", "port": 8123}, persist=False)
            await asyncio.sleep(0.05)
        event = await asyncio.wait_for(heard.queue.get(), 3)
        assert event.type == "links.changed" and event.id is None  # nothing new: no word in the feed
        await asyncio.sleep(0.4)
        assert heard.queue.empty()
        stored = db.call(lambda c: c.execute("SELECT COUNT(*) FROM events WHERE type = 'links.proposed'").fetchone())
        assert stored[0] == 1
        await rescanner.stop()
        db.close()

    asyncio.run(main())


def test_a_port_once_heard_is_evidence_after_its_process_stops(pair, tmp_path):
    """25.3 (§5.4: the port evidence held only while B's process listened): the process monitor keeps what listened
    in each project's folder, with when it was last seen. The evidence lives after the process stops, with its day -
    unless another project's process listens on that port now: then it is that one's."""
    from hub.db import Database, migrate
    from hub.events import EventBus
    from hub.processes import ProcessMonitor

    class Scanner:
        def __init__(self):
            self.pictures = [{"b": [{"pid": 7, "name": "python.exe", "ports": [8123]},
                                    {"pid": 8, "name": "hub", "ports": [9], "hub": True}]},  # not the hub's own
                             {"b": [{"pid": 7, "name": "python.exe", "ports": []}]}]  # fmt: skip

        def scan(self, projects):
            return self.pictures.pop(0)

    async def main():
        db = Database(data_paths().ensure().db)
        db.call(migrate)
        for p in pair:
            db.call(lambda c, p=p: c.execute("INSERT INTO projects (id, name, path) VALUES (?, ?, ?)",
                                             (p.id, p.name, p.path)))  # fmt: skip
        monitor = ProcessMonitor(EventBus(db), db, interval_s=0, scanner=Scanner())
        await monitor.sample()
        heard = db.call(links.remembered_ports)
        assert list(heard) == ["b"] and heard["b"][8123][0] == "python.exe"
        await monitor.sample()  # it stopped listening: kept, with when it was last seen
        stopped = db.call(links.remembered_ports)["b"][8123]
        assert stopped[0] == "python.exe" and stopped[1] >= heard["b"][8123][1]
        db.close()
        return stopped

    remembered = {"b": {8123: (asyncio.run(main())[0], "2026-11-05T18:30:00.000Z")}}
    uses = next(p for p in links.scan(list(pair), {}, remembered) if p["kind"] == "uses")["evidence"]
    said = next(line for line in uses if ":8123" in line and "src/client.py" in line)
    assert said.endswith("в папке back этот порт слушал python.exe, последний раз 2026-11-05")
    other = project(tmp_path / "other", "o")
    (tmp_path / "other").mkdir()
    taken = links.scan([*pair, other], {"o": {8123: "node.exe"}}, remembered)  # another one listens there now
    assert all("back этот порт" not in line for p in taken for line in p["evidence"])
    assert any("в папке other этот порт слушает node.exe" in line for p in taken for line in p["evidence"])


class Echo:
    name = "fake"

    def __init__(self):
        self.models = [Model("fake/echo", "fake", "echo", "Echo", "local", {}, {})]

    async def list_models(self):
        return self.models

    async def stream_chat(self, model_ref, messages, effort, cancel, tools=None):
        yield StreamEvent("content", "ок")
        yield StreamEvent("end", usage={"input_tokens": 1, "output_tokens": 1})


def test_links_api_and_a_linked_projects_state(pair):
    app = create_app(
        HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0)
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as hub:
        hub.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        front = hub.post("/v1/projects", json={"path": pair[0].path}).json()["id"]
        hub.post("/v1/projects", json={"path": pair[1].path})
        cline = app.state.db.call(lambda c: create_client(c, "cline"))
        assert hub.post("/v1/links/scan", headers={"Authorization": f"Bearer {cline}"}).status_code == 403
        scanned = hub.post("/v1/links/scan").json()
        found = {x["kind"] for x in scanned["links"]}
        assert scanned["added"] == 3 and found == {"uses", "deploys_with", "shares"}
        uses = next(x for x in scanned["links"] if x["kind"] == "uses")
        assert (
            hub.put(f"/v1/links/{uses['id']}", json={"status": "confirmed", "description": "REST"}).status_code == 200
        )
        assert hub.put(f"/v1/links/{uses['id']}", json={"kind": "loves"}).status_code == 422
        assert hub.put("/v1/links/999", json={"status": "confirmed"}).status_code == 404
        logged = hub.get("/v1/feed", params={"types": "link.confirmed"}).json()["events"]
        assert logged[0]["payload"] == {"a_name": "front", "b_name": "back", "kind": "uses", "description": "REST"}

        # a chat with front sees back in the map, and back's state too (D25)
        app.state.gateway.register(Echo())
        hub.portal.call(app.state.gateway.sync_catalog)
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [front]})
        hub.post(f"/v1/conversations/{conv}/messages", json={"content": "раз", "model_id": "fake/echo"})
        for _ in range(300):
            messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
            if len(messages) == 3:
                break
            hub.portal.call(asyncio.sleep, 0.02)
        blocks = {b["key"]: b["text"] for b in messages[1]["content"]}
        assert "- front -> back: uses (REST)" in blocks["map"]
        linked = next(text for key, text in blocks.items() if key.startswith("linked:"))
        assert linked.startswith('<linked_project_state project="back">')
        brief = next(text for key, text in blocks.items() if key.startswith("linked_project:"))  # its L1, briefly
        assert brief.startswith('<linked_project name="back" relation="front -> back: uses (REST)">')
        assert "Stack (from its files): Python" in brief and brief.endswith("</linked_project>")
        keys = [b["key"] for b in messages[1]["content"]]
        assert keys.index(next(k for k in keys if k.startswith("linked_project:"))) < keys.index(f"live:{front}")


def test_a_chats_map_holds_its_projects_and_the_linked_ones_or_those_the_user_ticked(pair, tmp_path):
    """«Стабилизация», portion 5 (the user's complaint 3 of 2026-11-27: the map named every project of AFO, those of
    nothing to the chat too): by default a chat's map holds its own projects and those a confirmed link joins to them
    - an old chat's too (no choice stored); the user ticks others or unticks, from the next message on; «Как по
    умолчанию» forgets the ticks; none ticked - no map."""
    other = tmp_path / "other"
    other.mkdir()
    (other / "README.md").write_text("Не про этот чат.\n", encoding="utf-8")
    app = create_app(
        HubSettings(paths=data_paths(), llama_swap_url="http://127.0.0.1:9", status_interval_s=0, process_interval_s=0)
    )
    with TestClient(app, base_url="http://127.0.0.1:8765") as hub:
        hub.headers["Authorization"] = "Bearer " + (data_paths().tokens / "app.token").read_text(encoding="utf-8")
        front = hub.post("/v1/projects", json={"path": pair[0].path}).json()["id"]
        back = hub.post("/v1/projects", json={"path": pair[1].path}).json()["id"]
        aside = hub.post("/v1/projects", json={"path": str(other)}).json()["id"]
        uses = next(x for x in hub.post("/v1/links/scan").json()["links"] if x["kind"] == "uses")
        hub.put(f"/v1/links/{uses['id']}", json={"status": "confirmed"})
        app.state.gateway.register(Echo())
        hub.portal.call(app.state.gateway.sync_catalog)
        conv = hub.post("/v1/conversations", json={}).json()["id"]
        hub.put(f"/v1/conversations/{conv}/projects", json={"project_ids": [front]})

        def the_map(text):
            hub.post(f"/v1/conversations/{conv}/messages", json={"content": text, "model_id": "fake/echo"})
            for _ in range(300):
                messages = hub.get(f"/v1/conversations/{conv}").json()["messages"]
                if messages[-1]["role"] == "assistant" and any(m["content"] == [{"type": "text", "text": text}]
                                                               for m in messages if m["role"] == "user"):  # fmt: skip
                    break
                hub.portal.call(asyncio.sleep, 0.02)
            layers = [b for m in messages if m["role"] == "system" for b in m["content"]]
            return next((b["text"] for b in reversed(layers) if b["key"] == "map"), "")

        shown = hub.get(f"/v1/conversations/{conv}").json()["context"]
        assert shown["map_projects"] is None and shown["map_chosen"] is False
        assert sorted(shown["map_shown"]) == sorted([front, back])
        first = the_map("раз")
        assert "- front" in first and "- back" in first and "- other" not in first, first
        assert first.startswith(context.MAP_HEAD)
        ticked = hub.put(f"/v1/conversations/{conv}/context", json={"map_projects": [front, aside, "gone"]}).json()
        assert ticked["map_shown"] == [front, aside] and ticked["map_chosen"] is True
        second = the_map("два")
        assert "- other" in second and "- back" not in second, second
        assert hub.put(f"/v1/conversations/{conv}/context", json={"map_projects": []}).json()["map_shown"] == []

        def contexts():
            return sum(m["role"] == "system" for m in hub.get(f"/v1/conversations/{conv}").json()["messages"])

        before = contexts()
        assert the_map("три") == second and contexts() == before + 1  # a context of its own, no new map: none ticked
        again = hub.put(f"/v1/conversations/{conv}/context", json={"map_default": True}).json()
        assert again["map_projects"] is None and sorted(again["map_shown"]) == sorted([front, back])
        assert "- back" in the_map("четыре")


def test_a_linked_project_in_brief(pair):
    back = pair[1]
    long_card = "## Назначение\n" + "API для фронта. " * 2000
    text = context.linked_layer(back, long_card, 'front -> back: uses (REST "v2")')
    assert text.startswith('<linked_project name="back" relation="front -> back: uses (REST \'v2\')">\nFolder: ')
    assert "Its card (confirmed by the user):\n## Назначение" in text and text.endswith("\n</linked_project>")
    assert context.tokens(text) <= limit("linked")  # shortened, the tags whole
    readme = "![logo](logo.png)\n[![CI](ci.svg)](ci)\n# back\nAPI сервиса\n"
    (back.root / "README.md").write_text(readme, encoding="utf-8")
    plain = context.linked_layer(back, None, "front -> back: uses")
    assert "Description: none yet" in plain and "Stack (from its files): Python" in plain
    assert "README.md (start):\n# back\nAPI сервиса" in plain and "logo" not in plain  # pictures left out
